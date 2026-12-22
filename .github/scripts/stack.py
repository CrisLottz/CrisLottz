"""The stack used most: the technologies used together in one project that carry the most code.

It reads every repository the token's user can see as owner, organization member or collaborator (forks left
out, and only those pushed to in the last STACK_DAYS days, so the card shows what is used now): their languages,
by GitHub's byte counts, and their manifests (package.json, requirements, pyproject.toml, composer.json,
Cargo.toml, go.mod, *.csproj, pubspec.yaml, docker-compose, Dockerfile, ...). Each project gets the technologies
it uses. Repositories whose names differ only by a part (-api, -web-client, -backend, ...) are one project, as a
web client and its API are; a repository kept under two owners (a copy in an organization) counts once.

A stack is a set of technologies used together in one project; its weight is the code of the projects that use
all of it. Technologies that are each the most used of their kind, but never in the same project, are not a
stack. The script takes the three technologies (at least one of them not a language) with the most code behind
them together, then adds every technology all of those projects also share: the card shows the whole stack
they have in common.

The Actions log of a public repository is public: without --verbose it prints no repository names, only counts
and the stack. It never writes repository names to its output either.

Usage: GITHUB_TOKEN=... python stack.py <out_dir> [--verbose]
Writes stack.svg and stack.json (the stack, its code and how many projects use it)."""
import base64, itertools, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

STACK_DAYS = 365          # repositories pushed to within this many days count
LANGUAGE_SHARE = 0.15     # a language counts in a project when it is at least this share of its code
MOST_SHOWN = 9            # logos on the card (three rows of three)
MANIFESTS_PER_REPO = 30
SKIP_DIRS = ("node_modules/", "vendor/", ".venv/", "venv/", "dist/", "build/", "site-packages/", "__pycache__/",
             "third_party/", ".next/", "bower_components/", "Pods/", "target/")
PART_SUFFIXES = ("-headless-api", "-web-client", "-webclient", "-frontend", "-backend", "-client", "-server",
                 "-api", "-web", "-app", "-mobile", "-admin", "-ui")

# id: (name, kind, logo). Kinds order the card: languages, then frameworks, data, databases and infrastructure.
CATALOG = {
    "typescript": ("TypeScript", "language", "typescript"), "javascript": ("JavaScript", "language", "javascript"),
    "python": ("Python", "language", "python"), "php": ("PHP", "language", "php"), "rust": ("Rust", "language", "rust"),
    "go": ("Go", "language", "go"), "csharp": ("C#", "language", "csharp"), "java": ("Java", "language", "openjdk"),
    "kotlin": ("Kotlin", "language", "kotlin"), "dart": ("Dart", "language", "dart"),
    "swift": ("Swift", "language", "swift"), "ruby": ("Ruby", "language", "ruby"), "c": ("C", "language", "c"),
    "cpp": ("C++", "language", "cplusplus"),
    "react": ("React", "frontend", "react"), "nextjs": ("Next.js", "frontend", "nextdotjs"),
    "vue": ("Vue.js", "frontend", "vuedotjs"), "nuxt": ("Nuxt", "frontend", "nuxt"),
    "svelte": ("Svelte", "frontend", "svelte"), "angular": ("Angular", "frontend", "angular"),
    "astro": ("Astro", "frontend", "astro"), "tailwind": ("Tailwind CSS", "frontend", "tailwindcss"),
    "vite": ("Vite", "frontend", "vite"), "threejs": ("Three.js", "frontend", "threedotjs"),
    "bootstrap": ("Bootstrap", "frontend", "bootstrap"), "mui": ("MUI", "frontend", "mui"),
    "jquery": ("jQuery", "frontend", "jquery"), "d3": ("D3", "frontend", "d3"),
    "electron": ("Electron", "app", "electron"), "tauri": ("Tauri", "app", "tauri"),
    "reactnative": ("React Native", "app", "react"), "expo": ("Expo", "app", "expo"),
    "flutter": ("Flutter", "app", "flutter"), "obsidian": ("Obsidian", "app", "obsidian"),
    "remotion": ("Remotion", "app", "remotion"),
    "node": ("Node.js", "backend", "nodedotjs"), "express": ("Express", "backend", "express"),
    "nestjs": ("NestJS", "backend", "nestjs"), "fastify": ("Fastify", "backend", "fastify"),
    "hono": ("Hono", "backend", "hono"), "fastapi": ("FastAPI", "backend", "fastapi"),
    "django": ("Django", "backend", "django"), "flask": ("Flask", "backend", "flask"),
    "laravel": ("Laravel", "backend", "laravel"), "symfony": ("Symfony", "backend", "symfony"),
    "livewire": ("Livewire", "backend", "livewire"), "dotnet": (".NET", "backend", "dotnet"),
    "spring": ("Spring", "backend", "spring"), "streamlit": ("Streamlit", "backend", "streamlit"),
    "telegram": ("Telegram Bot API", "backend", "telegram"),
    "sqlalchemy": ("SQLAlchemy", "data", "sqlalchemy"), "prisma": ("Prisma", "data", "prisma"),
    "drizzle": ("Drizzle", "data", "drizzle"), "pandas": ("pandas", "data", "pandas"),
    "numpy": ("NumPy", "data", "numpy"), "pytorch": ("PyTorch", "data", "pytorch"),
    "tensorflow": ("TensorFlow", "data", "tensorflow"),
    "mysql": ("MySQL", "database", "mysql"), "mariadb": ("MariaDB", "database", "mariadb"),
    "postgres": ("PostgreSQL", "database", "postgresql"), "mongodb": ("MongoDB", "database", "mongodb"),
    "redis": ("Redis", "database", "redis"), "sqlite": ("SQLite", "database", "sqlite"),
    "supabase": ("Supabase", "database", "supabase"), "firebase": ("Firebase", "database", "firebase"),
    "docker": ("Docker", "infra", "docker"), "azure": ("Azure", "infra", "azure"),
    "terraform": ("Terraform", "infra", "terraform"), "cloudflare": ("Cloudflare Workers", "infra", "cloudflareworkers"),
    "vercel": ("Vercel", "infra", "vercel"), "netlify": ("Netlify", "infra", "netlify"),
}
KIND_ORDER = ["language", "frontend", "app", "backend", "data", "database", "infra"]

LANGUAGES = {"TypeScript": "typescript", "JavaScript": "javascript", "Python": "python", "PHP": "php",
             "Rust": "rust", "Go": "go", "C#": "csharp", "Java": "java", "Kotlin": "kotlin", "Dart": "dart",
             "Swift": "swift", "Ruby": "ruby", "C": "c", "C++": "cpp", "Vue": "vue", "Svelte": "svelte",
             "Astro": "astro"}
NPM = {"react": "react", "react-dom": "react", "next": "nextjs", "vue": "vue", "nuxt": "nuxt", "svelte": "svelte",
       "@sveltejs/kit": "svelte", "@angular/core": "angular", "astro": "astro", "tailwindcss": "tailwind",
       "vite": "vite", "three": "threejs", "bootstrap": "bootstrap", "@mui/material": "mui", "jquery": "jquery",
       "d3": "d3", "electron": "electron", "@tauri-apps/api": "tauri", "react-native": "reactnative",
       "expo": "expo", "obsidian": "obsidian", "remotion": "remotion", "express": "express",
       "@nestjs/core": "nestjs", "fastify": "fastify", "hono": "hono", "prisma": "prisma",
       "@prisma/client": "prisma", "drizzle-orm": "drizzle", "mysql": "mysql", "mysql2": "mysql",
       "mariadb": "mariadb", "pg": "postgres", "postgres": "postgres", "mongoose": "mongodb", "mongodb": "mongodb",
       "redis": "redis", "ioredis": "redis", "better-sqlite3": "sqlite", "sqlite3": "sqlite",
       "@supabase/supabase-js": "supabase", "firebase": "firebase", "firebase-admin": "firebase",
       "wrangler": "cloudflare", "telegraf": "telegram", "grammy": "telegram", "node-telegram-bot-api": "telegram"}
NODE_SERVERS = {"express", "nestjs", "fastify", "hono"}
PYPI = {"fastapi": "fastapi", "django": "django", "flask": "flask", "sqlalchemy": "sqlalchemy",
        "flask-sqlalchemy": "sqlalchemy", "sqlmodel": "sqlalchemy", "pandas": "pandas", "numpy": "numpy",
        "torch": "pytorch", "tensorflow": "tensorflow", "streamlit": "streamlit", "pymysql": "mysql",
        "mysqlclient": "mysql", "mysql-connector-python": "mysql", "aiomysql": "mysql", "asyncmy": "mysql",
        "mariadb": "mariadb", "psycopg": "postgres", "psycopg2": "postgres", "psycopg2-binary": "postgres",
        "asyncpg": "postgres", "pymongo": "mongodb", "motor": "mongodb", "redis": "redis",
        "supabase": "supabase", "firebase-admin": "firebase", "python-telegram-bot": "telegram",
        "aiogram": "telegram", "pytelegrambotapi": "telegram"}
COMPOSER = {"laravel/framework": "laravel", "livewire/livewire": "livewire", "symfony/framework-bundle": "symfony"}
CARGO = {"tauri": "tauri"}
COMPOSE_IMAGES = {"mysql": "mysql", "mariadb": "mariadb", "postgres": "postgres", "mongo": "mongodb",
                  "redis": "redis"}
MANIFEST_NAMES = {"package.json", "pyproject.toml", "Pipfile", "composer.json", "Cargo.toml", "go.mod",
                  "pubspec.yaml", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
                  "pom.xml", "build.gradle", "build.gradle.kts"}

QUERY = """query($cursor: String) { viewer { login repositories(first: 100, after: $cursor, isFork: false,
  ownerAffiliations: [OWNER, ORGANIZATION_MEMBER, COLLABORATOR]) {
    pageInfo { hasNextPage endCursor }
    nodes { nameWithOwner isPrivate pushedAt defaultBranchRef { name }
      languages(first: 20, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } } }
} } }"""


def call(url, body=None, accept="application/vnd.github+json"):
    """One GitHub API call, with two retries on server errors; None when the thing is not there."""
    headers = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": accept,
               "User-Agent": "profile-stack-card", "X-GitHub-Api-Version": "2022-11-28"}
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=60) as r:
                raw = r.read()
                return raw if accept.endswith("raw") else json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code in (404, 409, 451):
                return None
            if e.code < 500 or attempt == 2:
                raise
        time.sleep(2 * (attempt + 1))


def repositories():
    """Every repository the token's user can see, as owner, organization member or collaborator (not forks)."""
    nodes, cursor = [], None
    while True:
        page = call("https://api.github.com/graphql", {"query": QUERY, "variables": {"cursor": cursor}})
        if page.get("errors"):
            raise SystemExit(f"GraphQL error: {page['errors'][0].get('message', 'unknown')}")
        repos = page["data"]["viewer"]["repositories"]
        nodes += repos["nodes"]
        if not repos["pageInfo"]["hasNextPage"]:
            return nodes
        cursor = repos["pageInfo"]["endCursor"]


def is_manifest(path):
    name = path.rsplit("/", 1)[-1]
    return (name in MANIFEST_NAMES or name.endswith(".csproj")
            or (name.startswith("requirements") and name.endswith(".txt")))


def technologies(repo):
    """The technologies one repository uses: its main languages, and what its manifests and files say."""
    found = set()
    edges = repo["languages"]["edges"]
    total = sum(e["size"] for e in edges) or 1
    for e in edges:
        tech = LANGUAGES.get(e["node"]["name"])
        if tech and e["size"] / total >= LANGUAGE_SHARE:
            found.add(tech)
    branch = (repo.get("defaultBranchRef") or {}).get("name")
    if not branch:
        return found
    nwo = repo["nameWithOwner"]
    tree = call(f"https://api.github.com/repos/{nwo}/git/trees/{urllib.parse.quote(branch)}?recursive=1")
    paths = [t["path"] for t in (tree or {}).get("tree", []) if t.get("type") == "blob"]
    paths = [p for p in paths if not any(f"/{d}" in f"/{p}" for d in SKIP_DIRS)]
    names = [p.rsplit("/", 1)[-1] for p in paths]
    if any(n == "Dockerfile" or n.endswith(".Dockerfile") for n in names):
        found.add("docker")
    if any(n.endswith(".bicep") for n in names) or any(p.startswith(".azure/") or p == "azure.yaml" for p in paths):
        found.add("azure")
    if any(n.endswith(".tf") for n in names):
        found.add("terraform")
    if any(n in ("wrangler.toml", "wrangler.json", "wrangler.jsonc") for n in names):
        found.add("cloudflare")
    if "vercel.json" in names:
        found.add("vercel")
    if "netlify.toml" in names:
        found.add("netlify")
    if any(n.endswith((".sqlite", ".sqlite3", ".db")) for n in names):
        found.add("sqlite")
    manifests = sorted((p for p in paths if is_manifest(p)), key=lambda p: p.count("/"))[:MANIFESTS_PER_REPO]
    for path in manifests:
        raw = call(f"https://api.github.com/repos/{nwo}/contents/{urllib.parse.quote(path)}"
                   f"?ref={urllib.parse.quote(branch)}", accept="application/vnd.github.raw")
        if raw:
            found |= from_manifest(path.rsplit("/", 1)[-1], raw.decode("utf-8", "replace"))
    if found & NODE_SERVERS:
        found.add("node")
    return found


def from_manifest(name, text):
    """The technologies a manifest names."""
    found = set()
    if name == "package.json":
        try:
            data = json.loads(text)
        except ValueError:
            return found
        for key in ("dependencies", "devDependencies", "peerDependencies"):
            for dep in (data.get(key) or {}):
                if dep in NPM:
                    found.add(NPM[dep])
    elif name.startswith("requirements") or name in ("pyproject.toml", "Pipfile"):
        for token in re.findall(r"(?im)(?:^|[\"'])\s*([A-Za-z0-9][A-Za-z0-9_.\-]*)\s*(?=\[|[<>=!~;\"']|\s*$|\s*=)",
                                text):
            tech = PYPI.get(token.lower().replace("_", "-"))
            if tech:
                found.add(tech)
    elif name == "composer.json":
        try:
            data = json.loads(text)
        except ValueError:
            return found
        for key in ("require", "require-dev"):
            for dep in (data.get(key) or {}):
                if dep in COMPOSER:
                    found.add(COMPOSER[dep])
    elif name == "Cargo.toml":
        for dep in re.findall(r"(?m)^\s*([A-Za-z0-9_\-]+)\s*=", text):
            if dep in CARGO:
                found.add(CARGO[dep])
    elif name.endswith(".csproj"):
        found.add("dotnet")
    elif name == "pubspec.yaml" and re.search(r"(?m)^\s*flutter\s*:", text):
        found.add("flutter")
    elif name in ("pom.xml", "build.gradle", "build.gradle.kts") and "springframework" in text:
        found.add("spring")
    elif "compose" in name:
        for image in re.findall(r"(?m)^\s*image:\s*[\"']?(?:[\w.\-]+/)?([a-z0-9]+)", text):
            if image in COMPOSE_IMAGES:
                found.add(COMPOSE_IMAGES[image])
    return found


def project_of(name):
    """Repositories whose names differ only by a part suffix are one project."""
    name = name.lower()
    for suffix in PART_SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def best_stack(projects):
    """The technologies used together carrying the most code: the best set of three (one at least not a
    language), then everything all the projects behind it share. Returns (stack, code, projects using it)."""
    best = None
    for techs, _ in projects.values():
        for size in (3, 2):
            trios = [set(c) for c in itertools.combinations(sorted(techs), size)
                     if any(CATALOG[t][1] != "language" for t in c)]
            if trios:
                break
        for trio in trios:
            behind = [(t, code) for t, code in projects.values() if trio <= t]
            code = sum(c for _, c in behind)
            key = (code, len(trio), sorted(trio))
            if best is None or key > best[0]:
                best = (key, trio, behind)
    if best is None:
        return [], 0, 0
    _, trio, behind = best
    shared = set.intersection(*(t for t, _ in behind))
    return sorted(shared, key=order), sum(c for _, c in behind), len(behind)


def order(tech):
    return (KIND_ORDER.index(CATALOG[tech][1]), CATALOG[tech][0].lower())


def luminance(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def logo(tech, x, y, size, icons):
    """A technology's logo at (x, y): its icon drawn in the card itself, never a link that can break."""
    icon = icons.get(CATALOG[tech][2])
    if icon is None:  # no logo kept for it: its initials in a ring, still not broken
        initials = escape(re.sub(r"[^A-Za-z0-9#+]", "", CATALOG[tech][0])[:2])
        return (f'<rect x="{x + 1}" y="{y + 1}" width="{size - 2}" height="{size - 2}" rx="8" fill="none" '
                f'stroke="#C2304F" stroke-width="2"/><text x="{x + size / 2}" y="{y + size / 2 + 6}" '
                f'text-anchor="middle" class="initials">{initials}</text>')
    if "svg" in icon:  # a logo in its own colours, kept whole
        return (f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="{icon["viewBox"]}">'
                f'{icon["svg"]}</svg>')
    color = icon["hex"] if luminance(icon["hex"]) > 0.18 else "E6EBF0"  # black logos on the dark card
    return (f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="0 0 24 24">'
            f'<path fill="#{color}" d="{icon["path"]}"/></svg>')


def render(stack, code, used_by, icons, today):
    """The card, in the colours of the profile's language cards."""
    width, height, columns = 400, 346, 3
    shown = stack[:MOST_SHOWN]
    rows = max(1, -(-len(shown) // columns))
    # Fewer logos are drawn bigger, and the grid sits in the middle of the space under the title.
    size, cell = {1: (64, 124), 2: (52, 120)}.get(rows, (46, 116))
    row_height = size + 36
    area_top, area_bottom = 58, height - 40
    top = area_top + (area_bottom - area_top - (rows * row_height - 8)) / 2
    parts = []
    for i, tech in enumerate(shown):
        row, col = divmod(i, columns)
        in_row = min(columns, len(shown) - row * columns)
        cx = width / 2 + (col - (in_row - 1) / 2) * cell
        y = top + row * row_height
        parts.append(logo(tech, cx - size / 2, y, size, icons))
        parts.append(f'<text x="{cx}" y="{y + size + 18}" text-anchor="middle" class="name">'
                     f'{escape(CATALOG[tech][0])}</text>')
    if not shown:
        parts.append(f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" class="name">'
                     'No stack found yet</text>')
    mb = code / 1_000_000
    note = (f"Used together in {used_by} project{'s' if used_by != 1 else ''} · {mb:.1f} MB of code · "
            f"{today:%d %b %Y}")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
<title id="title">Most used stack</title>
<desc id="desc">{escape(", ".join(CATALOG[t][0] for t in stack) or "none")}</desc>
<style>
.header {{ font: 600 18px 'Segoe UI', Ubuntu, Sans-Serif; fill: #C2304F; }}
.name {{ font: 400 12px 'Segoe UI', Ubuntu, Sans-Serif; fill: #E6EBF0; }}
.initials {{ font: 700 17px 'Segoe UI', Ubuntu, Sans-Serif; fill: #E6EBF0; }}
.note {{ font: 400 11px 'Segoe UI', Ubuntu, Sans-Serif; fill: #9198A1; }}
</style>
<rect x="0.5" y="0.5" rx="4.5" width="{width - 1}" height="{height - 1}" fill="#111214" stroke="#8C1D33"/>
<text x="25" y="35" class="header">Most used stack</text>
{chr(10).join(parts)}
<text x="25" y="{height - 18}" class="note">{escape(note)}</text>
</svg>
"""


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: GITHUB_TOKEN=... python stack.py <out_dir> [--verbose]")
    if not os.environ.get("GITHUB_TOKEN", "").strip():
        raise SystemExit("No token: the STACK_TOKEN secret is missing or empty (it needs a classic token with "
                         "repo and read:org). Nothing was published.")
    out, verbose = Path(sys.argv[1]), "--verbose" in sys.argv
    icons = json.loads((Path(__file__).with_name("stack_icons.json")).read_text(encoding="utf-8"))
    repos = repositories()
    # Without private repositories the token cannot be the right one: publishing would show the wrong stack.
    if not any(r["isPrivate"] for r in repos):
        raise SystemExit("The token sees no private repository: is STACK_TOKEN a classic token with repo and "
                         "read:org? Nothing was published.")
    since = datetime.now(timezone.utc) - timedelta(days=STACK_DAYS)
    recent = [r for r in repos if r.get("pushedAt") and
              datetime.fromisoformat(r["pushedAt"].replace("Z", "+00:00")) >= since]
    # One repository under two owners (a copy kept in an organization) counts once: its biggest copy.
    by_name = {}
    for repo in recent:
        code = sum(e["size"] for e in repo["languages"]["edges"])
        if not code:
            continue
        techs = technologies(repo)
        name = repo["nameWithOwner"].split("/", 1)[1].lower()
        known, before = by_name.get(name, (set(), 0))
        by_name[name] = (known | techs, max(before, code))
        if verbose:
            print(f"  {repo['nameWithOwner']} -> {project_of(name)}: {sorted(techs)} ({code / 1e6:.2f} MB)")
    projects = {}
    for name, (techs, code) in by_name.items():
        known, before = projects.get(project_of(name), (set(), 0))
        projects[project_of(name)] = (known | techs, before + code)
    projects = {k: v for k, v in projects.items() if v[0]}
    stack, code, used_by = best_stack(projects)
    print(f"{len(repos)} repositories read, {len(recent)} pushed to in the last {STACK_DAYS} days, "
          f"{len(projects)} projects with a known technology.")
    print(f"Most used stack: {', '.join(CATALOG[t][0] for t in stack) or 'none'} "
          f"({used_by} projects, {code / 1e6:.1f} MB)")
    out.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc)
    (out / "stack.svg").write_text(render(stack, code, used_by, icons, today), encoding="utf-8")
    (out / "stack.json").write_text(json.dumps({
        "stack": [CATALOG[t][0] for t in stack], "projects": used_by, "code_bytes": code,
        "updated": today.strftime("%Y-%m-%d")}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
