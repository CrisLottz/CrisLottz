"""The three stacks used most: technologies used together in the same projects, with the most lines of code behind them.

It reads every repository the token's user can see as owner, organization member or collaborator (forks left
out, and only those pushed to in the last STACK_DAYS days, so the card shows what is used now): their languages,
by GitHub's byte counts, and their manifests (package.json, requirements, pyproject.toml, composer.json,
Cargo.toml, go.mod, *.csproj, pubspec.yaml, docker-compose, Dockerfile, ...). Each project gets the technologies
it uses. Repositories whose names differ only by a part (-api, -web-client, -backend, ...) are one project, as a
web client and its API are; a repository kept under two owners (a copy in an organization) counts once.

A stack is a set of technologies used together in one project; its weight is the lines of code of the projects
that use all of it: every non-blank line of their source files on the default branch, whoever wrote it. Dependencies,
minified and generated files, data (JSON, YAML) and documentation are not code. Technologies that are each the most used of their kind, but never in the same project, are not a
stack. The script takes the three technologies (at least one of them not a language) with the most lines behind
them together, then adds every technology all of those projects also share: the whole stack they have in common. A
project counts for a stack only if the stack names its backend framework and its database, and a stack with more
technologies that keeps at least 90 % of those lines wins over a broader one. Those projects are then set aside and the next stack is found among
the rest, so the three stacks never share a project. A stack makes the card if it names a database, or if a project
behind it is big (BIG_PROJECT lines or more): a small project with no database (a static site) is not a whole stack,
but a large desktop app is, even one made only of languages. The card shows fewer rows rather than a small one.
Databases are read from dependencies, compose files, .env examples (DB_CONNECTION, DB_ENGINE, *_URL), Prisma schemas
and Django settings. The engine a .env example names in DB_ENGINE is the one the project runs on: it replaces the
drivers and defaults of other relational databases.
The card shows each stack's logos, how many projects use it, and their lines of code (34.5k).

A row names the main technologies, not every part, grouped by language: a framework, the language it is written in and
its other libraries (Astro, TypeScript, React). The group with the most code goes first and the database always after it;
styling (Tailwind) closes the row. None is under TECH_LINES lines (an Express file that only starts the site, a Vite configuration). A language has the
lines of its files; a library, those of the files that import it; a framework that wraps a whole front end (Astro,
Next.js), all the front-end code of the package that declares it. These overlap: a .tsx file counts for TypeScript, React and Astro.
A project the user has no commit in (an organization repository only others work on) is not their stack and does
not count.

The Actions log of a public repository is public: without --verbose it prints no repository names, only counts
and the stack. It never writes repository names to its output either.

Usage: GITHUB_TOKEN=... python stack.py <out_dir> [--verbose]
Writes stack.svg and stack.json (each stack, its projects and lines of code)."""
import base64, io, itertools, json, os, re, sys, tarfile, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import crt

STACK_DAYS = 365          # repositories pushed to within this many days count
LANGUAGE_SHARE = 0.15     # a language counts in a project when it is at least this share of its code...
LANGUAGE_BYTES = 40_000   # ...or this much of it, however big the project is
BIG_PROJECT = 25_000      # a project with this many lines makes the card without a database
TOP = 3                   # stacks on the card
SPECIFIC_SHARE = 0.9      # a stack with more technologies wins if it keeps this share of the lines
TECH_LINES = 500          # a technology with fewer lines than this in a stack is not named (databases always are)
MOST_SHOWN = 8            # logos in a stack's row
MANIFESTS_PER_REPO = 30
READERS = 6               # repositories read at the same time
SKIP_DIRS = ("node_modules/", "vendor/", ".venv/", "venv/", "dist/", "build/", "site-packages/", "__pycache__/",
             "third_party/", ".next/", "bower_components/", "Pods/", "target/")
# What counts as code: source files, not data (JSON, YAML), documentation or notebooks.
CODE_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".php", ".rs", ".go", ".cs", ".java", ".kt",
                 ".kts", ".dart", ".swift", ".rb", ".c", ".h", ".cpp", ".hpp", ".cc", ".vue", ".svelte", ".astro",
                 ".css", ".scss", ".sass", ".less", ".html", ".sql", ".sh", ".ps1", ".bat", ".tf", ".bicep")
NOT_WRITTEN = re.compile(r"\.min\.|\.bundle\.|\.generated\.|\.g\.dart$|\.d\.ts$|_pb2\.py$")   # by its name
GENERATED = re.compile(rb"@generated|auto-?generated|generated by|do not edit", re.I)          # by its first lines
MINIFIED_LINE = 500       # a file whose lines are longer than this on average is minified
PART_SUFFIXES = ("-headless-api", "-web-client", "-webclient", "-frontend", "-backend", "-client", "-server",
                 "-api", "-web", "-app", "-mobile", "-admin", "-ui")

# id: (name, kind, logo). The order of the kinds only breaks ties: a row goes by lines (main_technologies).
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
KIND_ORDER = ["language", "frontend", "app", "database", "backend", "data", "infra"]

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
# How a file shows that it uses a technology, besides importing an npm package of NPM. Python: by module name.
PY_MODULES = {"fastapi": "fastapi", "django": "django", "rest_framework": "django", "flask": "flask",
              "sqlalchemy": "sqlalchemy", "flask_sqlalchemy": "sqlalchemy", "sqlmodel": "sqlalchemy",
              "pandas": "pandas", "numpy": "numpy", "torch": "pytorch", "tensorflow": "tensorflow",
              "streamlit": "streamlit", "telegram": "telegram", "aiogram": "telegram", "telebot": "telegram"}
PHP_MARKS = {"laravel": re.compile(r"Illuminate\\|\bRoute::|@(?:extends|section|csrf|if|foreach)\b"),
             "livewire": re.compile(r"Livewire\\|<livewire:|@livewire"), "symfony": re.compile(r"Symfony\\")}
JS_IMPORT = re.compile(r"""(?:\bfrom|\bimport|\brequire\()\s*\(?\s*['"]((?:@[\w.\-]+/)?[\w.\-]+)""")
PY_IMPORT = re.compile(r"(?m)^\s*(?:from|import)\s+(\w+)")
TAILWIND_CLASS = re.compile(r"""class(?:Name)?=["'{][^>]*\b(?:flex|grid|[pm][xytblr]?-\d|text-(?:xs|sm|lg|xl|\w+-\d+)|"""
                            r"""bg-\w+|rounded|w-\w+)""")
SUFFIX_LANGUAGES = {".ts": "typescript", ".tsx": "typescript", ".js": "javascript", ".jsx": "javascript",
                    ".mjs": "javascript", ".cjs": "javascript", ".py": "python", ".php": "php", ".rs": "rust",
                    ".go": "go", ".cs": "csharp", ".java": "java", ".kt": "kotlin", ".kts": "kotlin",
                    ".dart": "dart", ".swift": "swift", ".rb": "ruby", ".c": "c", ".h": "c", ".cpp": "cpp",
                    ".hpp": "cpp", ".cc": "cpp"}
JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".astro", ".vue", ".svelte")
FRONT_END = JS_SUFFIXES + (".css", ".scss", ".sass", ".less", ".html")
# Frameworks that wrap a whole project: its files do not import them, so all its code of these kinds is theirs.
WRAPPERS = {"astro": FRONT_END, "nextjs": FRONT_END, "nuxt": FRONT_END, "svelte": FRONT_END, "vue": FRONT_END,
            "angular": FRONT_END, "expo": FRONT_END, "tauri": (".rs",), "flutter": (".dart",),
            "dotnet": (".cs",), "spring": (".java", ".kt")}
# The language each technology belongs to, to name them together. TypeScript and JavaScript are one family.
FAMILIES = {
    "python": {"python", "django", "flask", "fastapi", "streamlit", "sqlalchemy", "pandas", "numpy", "pytorch",
               "tensorflow"},
    "php": {"php", "laravel", "livewire", "symfony"},
    "js": {"typescript", "javascript", "react", "nextjs", "vue", "nuxt", "svelte", "angular", "astro", "threejs",
           "mui", "jquery", "d3", "electron", "reactnative", "expo", "obsidian", "remotion", "node", "express",
           "nestjs", "fastify", "hono", "prisma", "drizzle"},
    "rust": {"rust", "tauri"}, "dart": {"dart", "flutter"}, "csharp": {"csharp", "dotnet"},
    "jvm": {"java", "kotlin", "spring"},
}
STYLING = {"tailwind", "bootstrap"}
NOT_NAMED = {"vite", "pandas"}   # parts of a stack, not what it is built on: a build tool and a helper library
COMPOSER = {"laravel/framework": "laravel", "livewire/livewire": "livewire", "symfony/framework-bundle": "symfony"}
CARGO = {"tauri": "tauri"}
COMPOSE_IMAGES = {"mysql": "mysql", "mariadb": "mariadb", "postgres": "postgres", "mongo": "mongodb",
                  "redis": "redis"}
MANIFEST_NAMES = {"package.json", "pyproject.toml", "Pipfile", "composer.json", "Cargo.toml", "go.mod",
                  "pubspec.yaml", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
                  "pom.xml", "build.gradle", "build.gradle.kts", ".env.example", ".env.sample", ".env.template",
                  ".env.dist", "schema.prisma", "settings.py"}
DATABASES = {t for t, (_, kind, _) in CATALOG.items() if kind == "database"}
RELATIONAL = {"mysql", "mariadb", "postgres", "sqlite"}
# The server side of a stack: a project counts for a stack only if the stack names its backend framework and its
# database (a Flask app and a Laravel app are not one stack because both use React).
SERVER_SIDE = [{t for t, (_, kind, _) in CATALOG.items() if kind == k} for k in ("backend", "database")]
# The scheme of a connection URL, or Laravel's DB_CONNECTION, to the database it names.
DB_SCHEMES = {"postgres": "postgres", "postgresql": "postgres", "pgsql": "postgres", "mysql": "mysql",
              "mariadb": "mariadb", "sqlite": "sqlite", "sqlite3": "sqlite", "mongodb": "mongodb", "redis": "redis",
              "rediss": "redis"}

QUERY = """query($cursor: String, $me: ID!) { viewer { repositories(first: 100, after: $cursor, isFork: false,
  affiliations: [OWNER, ORGANIZATION_MEMBER, COLLABORATOR],
  ownerAffiliations: [OWNER, ORGANIZATION_MEMBER, COLLABORATOR]) {
    pageInfo { hasNextPage endCursor }
    nodes { nameWithOwner isPrivate pushedAt
      defaultBranchRef { name target { ... on Commit { history(author: {id: $me}) { totalCount } } } }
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
    me = call("https://api.github.com/graphql", {"query": "query { viewer { id } }"})["data"]["viewer"]["id"]
    while True:
        page = call("https://api.github.com/graphql", {"query": QUERY, "variables": {"cursor": cursor, "me": me}})
        if page.get("errors"):
            raise SystemExit(f"GraphQL error: {page['errors'][0].get('message', 'unknown')}")
        repos = page["data"]["viewer"]["repositories"]
        nodes += repos["nodes"]
        if not repos["pageInfo"]["hasNextPage"]:
            return nodes
        cursor = repos["pageInfo"]["endCursor"]


def lines_in(path, data):
    """The non-blank lines of a source file; 0 for a file that is not code or that nobody wrote by hand."""
    name = path.rsplit("/", 1)[-1].lower()
    if (not name.endswith(CODE_SUFFIXES) or NOT_WRITTEN.search(name) or any(f"/{d}" in f"/{path}" for d in SKIP_DIRS)
            or GENERATED.search(b"\n".join(data.split(b"\n", 5)[:5]))):
        return 0
    lines = [line for line in data.splitlines() if line.strip()]
    return 0 if lines and len(data) / len(lines) > MINIFIED_LINE else len(lines)


def technologies_in(suffix, text):
    """The technologies a source file is written with: its language, and what it imports."""
    found = {SUFFIX_LANGUAGES[suffix]} if suffix in SUFFIX_LANGUAGES else set()
    if suffix in JS_SUFFIXES:
        found |= {NPM[name] for name in JS_IMPORT.findall(text) if name in NPM}
    elif suffix == ".py":
        found |= {PY_MODULES[name] for name in PY_IMPORT.findall(text) if name in PY_MODULES}
    elif suffix == ".php":
        found |= {tech for tech, mark in PHP_MARKS.items() if mark.search(text)}
    if suffix in JS_SUFFIXES + (".php", ".html") and TAILWIND_CLASS.search(text):
        found.add("tailwind")
    return found - NOT_NAMED


def lines_of_code(repo):
    """The lines of code of a repository's default branch, and those of each technology, counted in its tarball: the
    API only gives bytes. A wrapper has the code under the package.json that declares it (in a monorepo, the mobile
    app's Expo does not take the web's code), or the whole repository's when none does."""
    branch = urllib.parse.quote(repo["defaultBranchRef"]["name"])
    raw = call(f"https://api.github.com/repos/{repo['nameWithOwner']}/tarball/{branch}", accept="application/vnd.github.raw")
    if raw is None:  # counting it as 0 would publish a wrong ranking
        raise SystemExit("A repository's code could not be downloaded. Nothing was published.")
    files, packages, by_tech = [], {}, Counter()   # packages: the folders that declare each wrapper
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for member in tar:
            path = member.name.partition("/")[2]  # without the tarball's own top folder
            if member.isfile() and path.endswith("package.json") and not any(f"/{d}" in f"/{path}" for d in SKIP_DIRS):
                text = tar.extractfile(member).read().decode("utf-8", "replace")
                for tech in from_manifest("package.json", text) & set(WRAPPERS):
                    packages.setdefault(tech, []).append(path[:-len("package.json")])
            elif member.isfile() and path.lower().endswith(CODE_SUFFIXES):
                data = tar.extractfile(member).read()
                lines = lines_in(path, data)
                if lines:
                    suffix = os.path.splitext(path)[1].lower()
                    for tech in technologies_in(suffix, data.decode("utf-8", "replace")):
                        by_tech[tech] += lines
                    files.append((path, suffix, lines))
    for tech, suffixes in WRAPPERS.items():
        by_tech[tech] = sum(lines for path, suffix, lines in files
                            if suffix in suffixes and path.startswith(tuple(packages.get(tech, [""]))))
    return sum(lines for _, _, lines in files), by_tech


def short_number(n):
    """34500 -> 34.5k, 1200000 -> 1.2M; under a thousand, as it is."""
    if n < 1000:
        return str(n)
    return f"{n / 1000:.1f}k" if n < 999_950 else f"{n / 1e6:.1f}M"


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
        if tech and (e["size"] / total >= LANGUAGE_SHARE or e["size"] >= LANGUAGE_BYTES):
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
    engine = None
    for path in manifests:
        raw = call(f"https://api.github.com/repos/{nwo}/contents/{urllib.parse.quote(path)}"
                   f"?ref={urllib.parse.quote(branch)}", accept="application/vnd.github.raw")
        if raw:
            name, text = path.rsplit("/", 1)[-1], raw.decode("utf-8", "replace")
            found |= from_manifest(name, text)
            if name.startswith(".env"):
                engine = engine or database_engine(text)
    if engine:
        found = (found - RELATIONAL) | {engine}
    if found & NODE_SERVERS:
        found.add("node")
    return found


def database_engine(text):
    """The database a .env example sets in DB_ENGINE (django.db.backends.mysql), or None."""
    match = re.search(r"(?im)^\s*DB_ENGINE\s*=\s*[\"']?(?:[\w]+\.)*([a-z0-9]+)", text)
    return DB_SCHEMES.get(match.group(1).lower()) if match else None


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
        for token in re.findall(r"(?im)(?:^|[\"'])\s*([A-Za-z0-9][A-Za-z0-9_.\-]*)\s*(?=[\[(<>=!~;\"']|$)",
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
    elif name.startswith(".env"):
        # Only which database: the values themselves are never kept or printed.
        schemes = re.findall(r"(?im)^\s*DB_CONNECTION\s*=\s*[\"']?([a-z0-9]+)", text)
        schemes += re.findall(r"(?im)^\s*[A-Z0-9_]*_URL\s*=\s*[\"']?([a-z0-9]+)(?:\+[a-z0-9]+)?://", text)
        found |= {DB_SCHEMES[s.lower()] for s in schemes if s.lower() in DB_SCHEMES}
    elif name == "schema.prisma":
        for provider in re.findall(r'(?s)datasource\s+\w+\s*\{[^}]*?provider\s*=\s*"([a-z]+)"', text):
            if provider in DB_SCHEMES:
                found.add(DB_SCHEMES[provider])
    elif name == "settings.py":
        if "INSTALLED_APPS" in text and "django" in text:
            found.add("django")
        for engine in re.findall(r"django\.db\.backends\.([a-z0-9]+)", text):
            if engine in DB_SCHEMES:
                found.add(DB_SCHEMES[engine])
    return found


def project_of(name):
    """Repositories whose names differ only by a part suffix are one project."""
    name = name.lower()
    for suffix in PART_SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def candidates(projects):
    """Every stack the projects make. For each set of three technologies of a project (two when it has only two,
    one at least not a language), the projects that use all of it; the stack is everything those projects share.
    A project counts only if the stack names its backend framework and its database: when the projects share none,
    the ones that use them are left out and the stack is what the rest share. Returns {projects: (stack, lines)}."""
    found = {}
    for project in projects.values():
        techs = project["techs"]
        for size in (3, 2):
            sets = [frozenset(c) for c in itertools.combinations(sorted(techs), size)
                    if any(CATALOG[t][1] != "language" for t in c)]
            if sets:
                break
        if not sets and len(techs) > 1:  # a project made only of languages (Rust and Python)
            sets = [frozenset(techs)]
        for trio in sets:
            behind = [k for k, p in projects.items() if trio <= p["techs"]]
            for side in SERVER_SIDE:
                if behind and not set.intersection(*(projects[k]["techs"] for k in behind)) & side:
                    behind = [k for k in behind if not projects[k]["techs"] & side]
            behind = frozenset(behind)
            if not behind or behind in found:
                continue
            shared = frozenset.intersection(*(frozenset(projects[k]["techs"]) for k in behind))
            found[behind] = (shared, sum(projects[k]["lines"] for k in behind))
    return found


def best_stack(projects):
    """The stack with the most lines of code behind it, or a more specific one: a stack that adds technologies and
    keeps nearly all of those lines says more (Django rather than plain Python when
    the only other project behind the broad one is a small Flask app). Only a stack that names a
    database, or with a big project behind it, counts.
    Returns (stack, its projects)."""
    found = {behind: item for behind, item in candidates(projects).items()
             if item[0] & DATABASES or max(projects[k]["lines"] for k in behind) >= BIG_PROJECT}
    if not found:
        return [], []

    def weight(item):
        stack, lines = item[1]
        return lines, len(stack), sorted(stack)

    behind, (shared, lines) = max(found.items(), key=weight)
    closer = [item for item in found.items() if item[1][0] > shared and item[1][1] >= SPECIFIC_SHARE * lines]
    if closer:
        behind, (shared, _) = max(closer, key=weight)
    return sorted(shared, key=order), sorted(behind)


def top_stacks(projects, count=TOP):
    """The stacks used most, each from projects the ones before it did not take."""
    left, stacks = dict(projects), []
    while left and len(stacks) < count:
        stack, behind = best_stack(left)
        if not stack:
            break
        by_tech = sum((left[k]["by_tech"] for k in behind), Counter())
        stacks.append({"techs": main_technologies(stack, by_tech), "projects": len(behind),
                       "lines": sum(left[k]["lines"] for k in behind)})
        for k in behind:
            del left[k]
    # A round may have needed a database the projects left after it did not have: the card ranks by lines.
    return sorted(stacks, key=lambda st: st["lines"], reverse=True)


def family(tech):
    """The language family a technology belongs to; its own name when it has none."""
    return next((name for name, members in FAMILIES.items() if tech in members), tech)


def main_technologies(techs, by_tech):
    """A stack's technologies as its row names them, without the ones that have almost no code: one group per
    language (its main framework, the language, the rest), the group with the most code first, then the databases
    whatever their code, the other groups, and styling last."""
    ranked = sorted(techs, key=lambda t: (-by_tech[t], order(t)))
    databases = [t for t in ranked if t in DATABASES]
    others = [t for t in ranked if t not in DATABASES]
    others = [t for t in others if by_tech[t] >= TECH_LINES] or others[:1]
    groups = {}
    for tech in sorted(others, key=lambda t: t in STYLING):  # by code, styling last
        groups.setdefault(family(tech), []).append(tech)
    rows = []
    for group in groups.values():
        languages = [t for t in group if CATALOG[t][1] == "language"]
        frameworks = [t for t in group if CATALOG[t][1] in ("frontend", "app", "backend")]
        lead = frameworks[:1] + languages
        rows.append(lead + [t for t in group if t not in lead])
    return rows[0] + databases + [t for row in rows[1:] for t in row] if rows else databases


def order(tech):
    return (KIND_ORDER.index(CATALOG[tech][1]), CATALOG[tech][0].lower())


def contrast(hex_color, background="111214"):
    """WCAG contrast ratio of a colour against the card's background (1 to 21)."""
    def luminance(color):
        channels = (int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    light, dark = sorted((luminance(hex_color), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def logo(tech, x, y, size, icons):
    """A technology's logo at (x, y): its icon drawn in the card itself, never a link that can break."""
    icon = icons.get(CATALOG[tech][2])
    if icon is None:  # no logo kept for it: its initials in a ring, still not broken
        initials = escape(re.sub(r"[^A-Za-z0-9#+]", "", CATALOG[tech][0])[:2])
        return (f'<rect x="{x + 1}" y="{y + 1}" width="{size - 2}" height="{size - 2}" rx="6" fill="none" '
                f'stroke="#C2304F" stroke-width="2"/><text x="{x + size / 2}" y="{y + size * 0.64:.1f}" '
                f'text-anchor="middle" class="initials" font-size="{size * 0.4:.0f}">{initials}</text>')
    if "svg" in icon:  # a logo in its own colours, kept whole
        return (f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="{icon["viewBox"]}">'
                f'{icon["svg"]}</svg>')
    # A logo too dark to read on the card (under WCAG's 3:1 for graphics, like SQLite's navy) is drawn light.
    color = icon["hex"] if contrast(icon["hex"]) >= 3 else "E6EBF0"
    return (f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="0 0 24 24">'
            f'<path fill="#{color}" d="{icon["path"]}"/></svg>')


def text_width(text, size):
    """About how wide a line of Segoe UI is: narrow, wide and ordinary letters."""
    narrow, wide = set("iljtfrI.,:;'|!() ·"), set("mwMWOQGDHNCU@")
    return size * sum(0.32 if c in narrow else 0.7 if c in wide or c.isupper() else 0.56 for c in text)


# Shorter names for a stack whose line of names does not fit.
SHORT_NAMES = {"typescript": "TS", "javascript": "JS", "tailwind": "Tailwind", "postgres": "Postgres",
               "cloudflare": "Workers", "telegram": "Telegram", "reactnative": "RN", "tensorflow": "TF",
               "node": "Node", "nextjs": "Next"}


def fitted(techs, width):
    """The names of a stack and a font size they fit in: 12 px, else 11, else shorter names, else as many whole
    names as fit and how many are left ("+2"), never a name cut in half."""
    full = " · ".join(CATALOG[t][0] for t in techs)
    for size in (12, 11):
        if text_width(full, size) <= width:
            return full, size
    names = [SHORT_NAMES.get(t, CATALOG[t][0]) for t in techs]
    for shown in range(len(names), 0, -1):
        text = " · ".join(names[:shown]) + (f" +{len(names) - shown}" if shown < len(names) else "")
        if text_width(text, 11) <= width:
            return text, 11
    return text, 11  # not even the first name fits: it and the count, overflowing a little


def render(stacks, icons, today):
    """The card, in the colours of the profile's language cards: one row per stack, with its rank, its logos,
    their names, and how many projects and lines of code it has."""
    width, height, row_height, size, gap = 400, 346, 92, 30, 10
    parts = []
    for rank, stack in enumerate(stacks, 1):
        top = 54 + (rank - 1) * row_height
        parts.append(f'<circle cx="37" cy="{top + 15}" r="12" fill="none" stroke="#8C1D33"/>'
                     f'<text x="37" y="{top + 20}" text-anchor="middle" class="rank">{rank}</text>')
        for i, tech in enumerate(stack["techs"][:MOST_SHOWN]):
            parts.append(logo(tech, 62 + i * (size + gap), top, size, icons))
        names, font = fitted(stack["techs"], width - 62 - 25)
        parts.append(f'<text x="62" y="{top + 50}" class="name" font-size="{font}">{escape(names)}</text>')
        projects = f"{stack['projects']} project{'s' if stack['projects'] != 1 else ''}"
        lines = f"{short_number(stack['lines'])} lines of code"
        parts.append(f'<text x="62" y="{top + 67}" class="note">{projects} · {lines}</text>')
        if rank < len(stacks):
            parts.append(f'<line x1="25" x2="{width - 25}" y1="{top + 81}" y2="{top + 81}" stroke="#26282E"/>')
    if not stacks:
        parts.append(f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" class="name">'
                     'No stack found yet</text>')
    summary = "; ".join(", ".join(CATALOG[t][0] for t in st["techs"]) for st in stacks) or "none"
    # With the CRT look of the profile's other images (crt.py).
    return crt.apply(f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
<title id="title">Most used stacks</title>
<desc id="desc">{escape(summary)}</desc>
<style>
.header {{ font: 600 18px 'Segoe UI', Ubuntu, Sans-Serif; fill: #C2304F; }}
.rank {{ font: 700 13px 'Segoe UI', Ubuntu, Sans-Serif; fill: #C2304F; }}
.name {{ font: 400 12px 'Segoe UI', Ubuntu, Sans-Serif; fill: #E6EBF0; }}
.initials {{ font: 700 12px 'Segoe UI', Ubuntu, Sans-Serif; fill: #E6EBF0; }}
.note {{ font: 400 11px 'Segoe UI', Ubuntu, Sans-Serif; fill: #9198A1; }}
.date {{ font: 400 10px 'Segoe UI', Ubuntu, Sans-Serif; fill: #6E7681; }}
</style>
<rect x="0.5" y="0.5" rx="4.5" width="{width - 1}" height="{height - 1}" fill="#111214" stroke="#8C1D33"/>
<text x="25" y="35" class="header">Most used stacks</text>
<text x="{width - 25}" y="34" text-anchor="end" class="date">{today:%d %b %Y}</text>
{chr(10).join(parts)}
</svg>
""")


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
    recent = [r for r in recent if r["languages"]["edges"] and r.get("defaultBranchRef")]
    with ThreadPoolExecutor(READERS) as pool:
        read = list(pool.map(lambda r: (r, technologies(r), *lines_of_code(r)), recent))
    by_name = {}
    for repo, techs, lines, by_tech in read:
        by_tech = Counter({t: n for t, n in by_tech.items() if t in techs})
        target = repo["defaultBranchRef"].get("target") or {}
        commits = (target.get("history") or {}).get("totalCount", 0)
        name = repo["nameWithOwner"].split("/", 1)[1].lower()
        known = by_name.get(name, {"techs": set(), "lines": 0, "commits": 0, "by_tech": Counter()})
        by_name[name] = {"techs": known["techs"] | techs, "lines": max(known["lines"], lines),
                         "commits": max(known["commits"], commits),
                         "by_tech": by_tech if lines >= known["lines"] else known["by_tech"]}
        if verbose:
            print(f"  {repo['nameWithOwner']} -> {project_of(name)}: {sorted(techs)} ({lines:,} lines, {commits} commits) "
                  f"{dict(by_tech.most_common())}")
    projects = {}
    for name, repo in by_name.items():
        known = projects.get(project_of(name), {"techs": set(), "lines": 0, "commits": 0, "by_tech": Counter()})
        projects[project_of(name)] = {"techs": known["techs"] | repo["techs"], "lines": known["lines"] + repo["lines"],
                                      "commits": known["commits"] + repo["commits"],
                                      "by_tech": known["by_tech"] + repo["by_tech"]}
    # Only projects with the user's own commits: an organization repository only others work on is not their stack.
    projects = {k: v for k, v in projects.items() if v["techs"] and v["commits"]}
    stacks = top_stacks(projects)
    print(f"{len(repos)} repositories read, {len(recent)} pushed to in the last {STACK_DAYS} days, "
          f"{len(projects)} projects with a known technology and the user's commits.")
    for rank, stack in enumerate(stacks, 1):
        print(f"{rank}. {', '.join(CATALOG[t][0] for t in stack['techs'])} ({stack['projects']} projects, "
              f"{short_number(stack['lines'])} lines of code)")
    out.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc)
    (out / "stack.svg").write_text(render(stacks, icons, today), encoding="utf-8")
    (out / "stack.json").write_text(json.dumps({
        "stacks": [{"stack": [CATALOG[t][0] for t in st["techs"]], "projects": st["projects"],
                    "lines_of_code": st["lines"]} for st in stacks],
        "updated": today.strftime("%Y-%m-%d")}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
