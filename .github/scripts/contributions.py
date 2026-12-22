"""The GitHub contribution calendar, redrawn as SVG in the CrisLottz palette.

It copies the profile's own calendar: the same data (GraphQL contributionCalendar: total, months and each day's
level, which are GitHub's quartiles), the same sizes (10 px days, 3 px apart, rounded 2 px, a 28 px weekday column
with Mon, Wed and Fri, month labels on top), the same header, box and "Less ... More" legend, and GitHub's own
greys for text, borders and empty days. Only the four green levels become wine red.

Usage: GITHUB_TOKEN=... python contributions.py <user> <out_dir> [--palette github]
Writes contributions-dark.svg and contributions-light.svg; --palette github keeps GitHub's greens, to compare.
Both have the CRT look of the profile's other images (crt.py), half as strong on the light one: a full CRT layer
turns its pale days grey."""
import json, os, sys, urllib.request
from html import escape

import crt

QUERY = """query($login: String!) { user(login: $login) { contributionsCollection { contributionCalendar {
  totalContributions
  months { name firstDay totalWeeks }
  weeks { contributionDays { date weekday contributionLevel } }
} } } }"""

LEVELS = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]

CRT_STRENGTH = {"dark": 1.0, "light": 0.5}

# GitHub's Primer colours for the calendar, text and box; level 0 is the empty day
THEMES = {
    "dark": dict(fg="#f0f6fc", muted="#9198a1", border="#3d444d", cell_border="rgba(1,4,9,0.05)",
                 github=["#151b23", "#033a16", "#196c2e", "#2ea043", "#56d364"],
                 wine=["#151b23", "#4A1622", "#8C1D33", "#C2304F", "#E8738D"]),
    "light": dict(fg="#1f2328", muted="#59636e", border="#d1d9e0", cell_border="rgba(31,35,40,0.05)",
                  github=["#eff2f5", "#aceebb", "#4ac26b", "#2da44e", "#116329"],
                  wine=["#eff2f5", "#F3C6CF", "#E07A90", "#C2304F", "#8C1D33"]),
}
FONT = '-apple-system, BlinkMacSystemFont, &quot;Segoe UI&quot;, &quot;Noto Sans&quot;, Helvetica, Arial, sans-serif'

W = 770                     # the SVG's width; the table is centred in the box like on the profile
CELL, GAP, DOW = 10, 3, 28  # day size, border-spacing, weekday column
BOX_Y = 32                  # the header sits above the box


def fetch(user):
    req = urllib.request.Request("https://api.github.com/graphql",
                                 data=json.dumps({"query": QUERY, "variables": {"login": user}}).encode(),
                                 headers={"Authorization": f"bearer {os.environ['GITHUB_TOKEN']}",
                                          "Content-Type": "application/json", "User-Agent": "contribution-calendar"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if "errors" in data:
        sys.exit(f"GraphQL error: {data['errors']}")
    return data["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def svg(cal, theme, palette):
    t = THEMES[theme]
    colors = t[palette]
    weeks = cal["weeks"]
    table_w = GAP + DOW + GAP + len(weeks) * (CELL + GAP)
    x0 = (W - table_w) / 2                       # the table's left edge
    xw = x0 + GAP + DOW + GAP                    # the first week's column
    y_month = BOX_Y + 8 + 4 + GAP                # box padding, then the table's top spacing
    y_day = y_month + 13 + GAP                   # month row is 13 px tall
    table_bottom = y_day + 7 * (CELL + GAP)
    foot = table_bottom + 4 + 13                 # footer baseline (12 px text, 4 px padding)
    box_h = (foot + 5 + 4 + 8) - BOX_Y
    H = BOX_Y + box_h + 1
    o = []
    total = cal["totalContributions"]
    word = "contribution" if total == 1 else "contributions"
    o.append(f'<text x="0" y="20" font-size="16" fill="{t["fg"]}">{total:,} {word} in the last year</text>')
    o.append(f'<rect x="0.5" y="{BOX_Y + 0.5}" width="{W - 1}" height="{box_h}" rx="6" fill="none" stroke="{t["border"]}"/>')
    col = 0                                      # month labels, each at the first week of its run
    for m in cal["months"]:
        o.append(f'<text x="{xw + col * (CELL + GAP):.1f}" y="{y_month + 10}" font-size="12" fill="{t["fg"]}">{escape(m["name"][:3])}</text>')
        col += m["totalWeeks"]
    for r, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        o.append(f'<text x="{x0 + GAP:.1f}" y="{y_day + r * (CELL + GAP) + 9.5}" font-size="12" fill="{t["fg"]}">{name}</text>')
    for c, w in enumerate(weeks):
        for d in w["contributionDays"]:
            lv = LEVELS.index(d["contributionLevel"])
            o.append(f'<rect x="{xw + c * (CELL + GAP) + 0.5:.1f}" y="{y_day + d["weekday"] * (CELL + GAP) + 0.5}" width="9" height="9" rx="2" '
                     f'fill="{colors[lv]}" stroke="{t["cell_border"]}"><title>{d["date"]}</title></rect>')
    o.append(f'<text x="32" y="{foot}" font-size="12" fill="{t["muted"]}">Learn how we count contributions</text>')
    # the legend, right-aligned like GitHub's: Less, five days 4 px apart, More
    x = W - 32
    o.append(f'<text x="{x}" y="{foot}" font-size="12" fill="{t["muted"]}" text-anchor="end">More</text>')
    x -= 29 + 4 + CELL
    for lv in range(4, -1, -1):
        o.append(f'<rect x="{x + 0.5:.1f}" y="{foot - 9.5}" width="9" height="9" rx="2" fill="{colors[lv]}" stroke="{t["cell_border"]}"/>')
        x -= CELL + 4
    o.append(f'<text x="{x + CELL}" y="{foot}" font-size="12" fill="{t["muted"]}" text-anchor="end">Less</text>')
    return crt.apply(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
                     f'font-family="{FONT}">{"".join(o)}</svg>\n', CRT_STRENGTH[theme])


if __name__ == "__main__":
    args, palette = sys.argv[1:], "wine"
    if "--palette" in args:
        i = args.index("--palette")
        palette = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
    if len(args) != 2 or palette not in ("wine", "github"):
        sys.exit(__doc__)
    user, out = args
    cal = fetch(user)
    os.makedirs(out, exist_ok=True)
    for theme in THEMES:
        with open(os.path.join(out, f"contributions-{theme}.svg"), "w", encoding="utf-8") as f:
            f.write(svg(cal, theme, palette))
    print(f"{cal['totalContributions']} contributions, {len(cal['weeks'])} weeks -> {out}")
