"""Publish Looped Basis to zembihf.xyz (S3 s3bucketmz/veerock-site/static + CloudFront).

  python3 site/build_site.py                  # refresh the book, rebuild both pages into results/site/
  python3 site/deploy_site.py --dry-run       # write patched site files to results/site_patched/, upload nothing
  python3 site/deploy_site.py                 # back up, upload, invalidate

Idempotent (a second run updates the numbers, nothing is duplicated):
  1. uploads Strategies/LoopedBasis/index.html (full report), .../status/index.html (what is on now) and .../trades.csv
  2. strategies/index.html: Looped Basis takes the place of Leveraged Basis (Derive): first tab and first overview card
     in "Crypto Strategies"; the Leveraged Basis tab and card are removed; _CONTENT["looped-basis"] (iframe to the full
     report) is added before the ?s= handler, and _CONTENT["leveraged-basis"] points at it, so old links land here
  3. index.html (Strategy Desk): the Leveraged Basis card is removed and the Looped Basis card (styled like WeekendETH's)
     goes first, in the server HTML and in the React payload; "N systematic strategies" follows the number of cards
  4. data/strategy_desk.json: "looped-basis" signal line first, "leveraged-basis" entry removed (others untouched)
The old Derive report at /Strategies/LeveragedBasis/ is not touched (still reachable by its URL).
Live files are fetched right before patching (other projects edit the same pages).
Every overwritten file is first copied to veerock-site/backups/<UTC>-veerock-site-static-<path>.
index.txt (the client-side navigation payload) is not touched, same as the other strategy deploys.
Credentials: AWS_Key / AWS_Pass.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import boto3

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT_DIR, "results", "site")
PATCHED = os.path.join(ROOT_DIR, "results", "site_patched")
BUCKET, ROOT, DIST = "s3bucketmz", "veerock-site/static/", "E15IJW4438D21G"
ID, NAME, BASE = "looped-basis", "Looped Basis", "/Strategies/LoopedBasis/"
SUB = "HL ETH short · wstETH/USDC loop · instant unwind"
SRC, SRC_NAME, SRC_BASE, SRC_MARK = "weekend-eth", "WeekendETH Straddle", "/Strategies/WeekendETH/", "WeekendETH"   # we sit right after this one
FALLBACK, FB_NAME, FB_BASE, FB_MARK = "candle-cta", "CandleCTA ETH", "/Strategies/CandleCTA/", "CandleCTA"          # if WeekendETH is gone
OLD = "leveraged-basis"          # Leveraged Basis (Derive): Looped Basis takes its place
M = "−"
WORDS = {3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight", 9: "Nine", 10: "Ten"}


def pct(x, d=1):
    return ("+" if x >= 0 else M) + f"{abs(x):.{d}f}%"


def session():
    return boto3.session.Session(aws_access_key_id=os.environ["AWS_Key"], aws_secret_access_key=os.environ["AWS_Pass"])


def match_div(html, start):
    depth = 0
    for m in re.finditer(r'<div\b|</div>', html[start:]):
        depth += 1 if m.group(0) == '<div' else -1
        if depth == 0:
            return start + m.end()
    raise ValueError("unbalanced div")


def match_bracket(s, start):
    depth, in_str, i = 0, False, start
    while i < len(s):
        if s.startswith('\\"', i):
            in_str = not in_str
            i += 2
            continue
        if not in_str:
            if s[i] == '[':
                depth += 1
            elif s[i] == ']':
                depth -= 1
                if depth == 0:
                    return i + 1
        i += 1
    raise ValueError("unbalanced bracket")


# ---------------------------------------------------------------- strategies/index.html
BTN = r'<button class="strat-btn[^>]*data-strategy="%s"[^>]*>[^<]*</button>'


def drop_overview_card(html, sid):
    k = html.find(f"loadStrategy('{sid}',document.querySelector")
    if k > 0:
        a = html.rfind('<div class="card-hover', 0, k)
        html = html[:a].rstrip() + html[match_div(html, a):]
    return html


def patch_strategies(html, c):
    before = html
    # 1. take out our earlier insert and Leveraged Basis (Derive): its tab and overview card.
    #    Its _CONTENT entries stay in the script (unused); old ?s=leveraged-basis links are pointed at us below.
    for sid in (ID, OLD):
        html = re.sub(BTN % sid, "", html)
        html = drop_overview_card(html, sid)
    html = re.sub(r'\n// LoopedBasis-begin.*?// LoopedBasis-end', "", html, flags=re.S)

    # 2. tab button: first in the Crypto Strategies row (where Leveraged Basis was)
    row = re.search(r'Crypto Strategies</span><div class="flex flex-wrap justify-center gap-1\.5">', html)
    assert row, "Crypto Strategies tab row not found"
    tmpl = re.search(r'<button class="(strat-btn[^"]*)"', html[row.end():])
    assert tmpl, "no tab button to copy the style from"
    mine = f'<button class="{tmpl.group(1)}" data-strategy="{ID}" onclick="loadStrategy(\'{ID}\',this)">{NAME}</button>'
    html = html[:row.end()] + mine + html[row.end():]

    # 3. overview card: first in the Crypto Strategies grid
    grid = re.search(r'Crypto Strategies</h2>\s*<div class="grid[^"]*">', html)
    assert grid, "Crypto Strategies card grid not found"
    card = (f'\n    <div class="card-hover cursor-pointer rounded-2xl border border-vr-gold bg-gradient-to-b from-vr-gold/8 to-vr-card p-7 flex flex-col" '
            f'onclick="loadStrategy(\'{ID}\',document.querySelector(\'[data-strategy={ID}]\'))">\n'
            f'      <div class="font-serif text-2xl font-bold text-vr-text mb-1">{NAME}</div>\n'
            f'      <div class="text-vr-faint text-xs uppercase tracking-wide mb-4">{SUB}</div>\n'
            f'      <div class="grid grid-cols-2 gap-3 mb-5 flex-1">\n'
            f'        <div><div class="font-serif text-xl font-bold text-vr-gold">{pct(c["per_year"], 0)}</div><div class="text-vr-faint text-xs">Per Year (compounded)</div></div>\n'
            f'        <div><div class="font-serif text-xl font-bold text-vr-gold">{pct(c["last12"], 0)}</div><div class="text-vr-faint text-xs">Last 12 Months</div></div>\n'
            f'        <div><div class="font-serif text-xl font-bold text-vr-text">&#8722;{abs(c["maxdd"]):.1f}%</div><div class="text-vr-faint text-xs">Max DD · {c["liqs"]} liquidations</div></div>\n'
            f'        <div><div class="font-serif text-xl font-bold text-vr-text">{c["lev"]:.2f}&#215;</div><div class="text-vr-faint text-xs">Delta-neutral leverage</div></div>\n'
            f'      </div>\n      <span class="text-vr-gold text-xs font-semibold">View Strategy &#8594;</span>\n    </div>')
    html = html[:grid.end()] + card + html[grid.end():]

    # 4. strategy content, just before the ?s= deep-link handler (after every other _CONTENT assignment,
    #    so the leveraged-basis alias wins)
    anchor = "(function(){var p=new URLSearchParams(window.location.search)"
    i = html.find(anchor)
    assert i > 0, "deep-link handler not found"
    assert html.rfind(f'_CONTENT["{OLD}"] =', 0, len(html)) < i, "a Leveraged Basis assignment follows the anchor"
    content = (f'// LoopedBasis-begin: {NAME} (crypto) in the place of Leveraged Basis. Pages: {BASE} (+status/). '
               'Rendered by HyperliquidFunding_Levg site/build_site.py + site/deploy_site.py.\n'
               f'_CONTENT["{ID}"] = \'<div class="mb-10"><div class="flex items-center gap-2 mb-4"><span class="w-6 h-px bg-vr-gold"></span>'
               '<span class="text-vr-gold text-xs font-semibold tracking-widest uppercase">Crypto Strategy</span></div>'
               f'<h1 class="font-serif text-4xl md:text-5xl font-bold text-vr-text mb-4">{NAME}</h1>'
               '<p class="text-vr-muted text-lg max-w-2xl leading-relaxed">Delta-neutral ETH carry: short ETH perpetuals on Hyperliquid to collect funding, and hold the same ETH '
               'as wstETH looped on Compound III Arbitrum (wstETH collateral, USDC debt, LTV 75%). The book earns funding + staking &minus; borrow on '
               f'{c["lev"]:.2f}&times; its equity; USDC moves between the venues in about a minute, and a one-transaction unwind shrinks the loop before any liquidation. '
               f'Backtest {c["start"][:4]}&ndash;{c["end"][:4]} on 1-minute prices, reinvesting: {pct(c["per_year"], 0)} a year, last 12 months {pct(c["last12"], 0)}, '
               f'largest drawdown {M}{abs(c["maxdd"]):.1f}%, {c["liqs"]} liquidations. {c["year"]} so far {pct(c["ytd"])}. '
               f'<a href="{BASE}status/" class="text-vr-gold">What is on now &#8594;</a></p></div>'
               f'<iframe src="{BASE}index.html" title="{NAME} strategy page" style="width:100%;height:1400px;border:1px solid #e5e5ee;border-radius:12px;background:#ffffff" '
               'onload="try{var d=this.contentWindow.document;this.style.height=(d.documentElement.scrollHeight+32)+&#39;px&#39;}catch(e){}"></iframe>\';\n'
               f'_CONTENT["{OLD}"] = _CONTENT["{ID}"];\n// LoopedBasis-end\n')
    body = content.split("= '", 1)[1].rsplit("';", 1)[0]
    assert "'" not in body, "unescaped quote in _CONTENT"
    html = html[:i] + content + html[i:]
    assert re.search(BTN % OLD, html) is None and f"loadStrategy('{OLD}'" not in html
    assert html.count(f'data-strategy="{ID}"') == 1 and html.count(f'_CONTENT["{ID}"] =') == 1 and html.count(f"loadStrategy('{ID}'") == 2
    return html, html != before


# ---------------------------------------------------------------- index.html (Strategy Desk)
def note_text(c):
    return f'QTD {pct(c["qtd"])} · MTD {pct(c["mtd"])} · last 12m {pct(c["last12"])} · marked {c["marked"]} · '


def retarget(card, c, rsc, src):
    SRC, SRC_NAME, SRC_BASE, SRC_MARK = src
    card = card.replace(SRC_BASE, BASE).replace(SRC, ID)
    note = note_text(c)
    tone = "text-vr-green" if c["ytd"] >= 0 else "text-vr-red"
    if rsc:
        card = re.sub(r'(\\"children\\":\\")' + re.escape(SRC_NAME) + r'(\\")', lambda m: m.group(1) + NAME + m.group(2), card, count=1)
        card = re.sub(r'(text-vr-faint text-xs uppercase tracking-wide mb-6\\",\\"children\\":\\")(.*?)(\\")', lambda m: m.group(1) + SUB + m.group(3), card, count=1)
        card = re.sub(r'(sd-sigtext-' + ID + r'\\",\\"children\\":\\")(.*?)(\\")', lambda m: m.group(1) + c["signal"] + m.group(3), card)
        card = re.sub(r'font-serif text-2xl font-bold text-vr-(green|red|text)(\\",\\"id\\":\\"sd-pfval-' + ID + r'\\",\\"data-sd\\":\\"1\\",\\"children\\":\\")(.*?)(\\")',
                      lambda m: "font-serif text-2xl font-bold " + tone + m.group(2) + pct(c["ytd"]) + m.group(4), card)
        card = re.sub(r'(sd-pfdelta-' + ID + r'\\",\\"children\\":\\")(.*?)(\\")', lambda m: m.group(1) + c["year"] + m.group(3), card)
        card = re.sub(r'(sd-pfnote-' + ID + r'\\",\\"children\\":\[\\")(.*?)(\\")', lambda m: m.group(1) + note + m.group(3), card)
    else:
        card = card.replace(f">{SRC_NAME}</a>", f">{NAME}</a>", 1)
        card = re.sub(r'(<div class="text-vr-faint text-xs uppercase tracking-wide mb-6">)(.*?)(</div>)', lambda m: m.group(1) + SUB + m.group(3), card, count=1)
        card = re.sub(r'(id="sd-sigtext-' + ID + r'">)(.*?)(</span>)', lambda m: m.group(1) + c["signal"] + m.group(3), card)
        card = re.sub(r'font-serif text-2xl font-bold text-vr-(green|red|text)(" id="sd-pfval-' + ID + r'" data-sd="1">)(.*?)(</span>)',
                      lambda m: "font-serif text-2xl font-bold " + tone + m.group(2) + pct(c["ytd"]) + m.group(4), card)
        card = re.sub(r'(id="sd-pfdelta-' + ID + r'">)(.*?)(</span>)', lambda m: m.group(1) + c["year"] + m.group(3), card)
        card = re.sub(r'(id="sd-pfnote-' + ID + r'">)(.*?)(<a )', lambda m: m.group(1) + note + m.group(3), card)
    for need in (NAME, SUB, c["signal"], pct(c["ytd"]), note, BASE + "status/", tone):
        assert need in card, f"card retarget failed: {need}"
    assert SRC not in card and SRC_NAME not in card and SRC_MARK not in card
    return card


H_OPEN = '<div class="rounded-2xl border border-vr-border bg-vr-card p-7 flex flex-col">'
R_OPEN = '[\\"$\\",\\"div\\",null,{\\"className\\":\\"rounded-2xl border border-vr-border bg-vr-card p-7 flex flex-col\\"'


def drop_desk_card(html, sid):
    """Remove a Strategy Desk card from the server HTML and from the React payload."""
    k = html.find(f'id="sd-sigdot-{sid}"')
    if k > 0:
        a = html.rfind(H_OPEN, 0, k)
        html = html[:a] + html[match_div(html, a):]
    k = html.find(f'sd-sigdot-{sid}\\"')
    if k > 0:
        a = html.rfind(R_OPEN, 0, k)
        e = match_bracket(html, a)
        if html[a - 1] == ",":
            html = html[:a - 1] + html[e:]
        else:
            assert html[e] == ",", "desk card is neither preceded nor followed by a comma"
            html = html[:a] + html[e + 1:]
    return html


def patch_home(html, c):
    before = html
    html = drop_desk_card(drop_desk_card(html, ID), OLD)     # our earlier card, and Leveraged Basis (Derive)
    assert f"sd-sigdot-{ID}" not in html and f"sd-sigdot-{OLD}" not in html
    src = (SRC, SRC_NAME, SRC_BASE, SRC_MARK) if f'id="sd-sigdot-{SRC}"' in html else (FALLBACK, FB_NAME, FB_BASE, FB_MARK)
    # server HTML: style copied from the WeekendETH card, placed first (where Leveraged Basis was)
    k = html.find(f'id="sd-sigdot-{src[0]}"')
    assert k > 0, "WeekendETH / CandleCTA desk card not found"
    a = html.rfind(H_OPEN, 0, k)
    card = retarget(html[a:match_div(html, a)], c, False, src)
    first = html.rfind(H_OPEN, 0, html.find('id="sd-sigdot-'))
    html = html[:first] + card + html[first:]
    # React payload: same
    k = html.find(f'sd-sigdot-{src[0]}\\"')
    assert k > 0, "WeekendETH / CandleCTA card not found in the React payload"
    a = html.rfind(R_OPEN, 0, k)
    card = retarget(html[a:match_bracket(html, a)], c, True, src)
    first = html.rfind(R_OPEN, 0, html.find('sd-sigdot-', html.find(R_OPEN)))
    html = html[:first] + card + "," + html[first:]
    n = len(set(re.findall(r'id="sd-sigdot-([^"]+)"', html)))
    pat = r'\b(' + "|".join(WORDS.values()) + r') systematic strategies'
    assert len(re.findall(pat, html)) == 2, "expected the 'N systematic strategies' sentence twice"
    html = re.sub(pat, f"{WORDS[n]} systematic strategies", html)
    assert html.count(f"sd-pfval-{ID}") == 2 and html.count(f"sd-sigtext-{ID}") == 2 and html.count(f"sd-pfval-{src[0]}") == 2
    assert OLD not in html
    ids = re.findall(r'id="sd-sigdot-([^"]+)"', html)
    rsc = re.findall(r'sd-sigdot-([a-z0-9-]+)\\"', html)
    assert ids[0] == ID and rsc[0] == ID and ids == rsc, (ids, rsc)
    return html, html != before


def main():
    dry = "--dry-run" in sys.argv
    s3 = session().client("s3")
    get = lambda k: s3.get_object(Bucket=BUCKET, Key=ROOT + k)["Body"].read().decode("utf-8")  # noqa: E731
    c = json.load(open(os.path.join(SITE, "desk_card.json")))
    changes = {}
    for k, ct in (("Strategies/LoopedBasis/index.html", "text/html"), ("Strategies/LoopedBasis/status/index.html", "text/html"),
                  ("Strategies/LoopedBasis/trades.csv", "text/csv")):
        changes[k] = (open(os.path.join(SITE, k)).read(), ct)
    st, ch = patch_strategies(get("strategies/index.html"), c)
    if ch:
        changes["strategies/index.html"] = (st, "text/html")
    home, ch = patch_home(get("index.html"), c)
    if ch:
        changes["index.html"] = (home, "text/html")
    feed = json.loads(get("data/strategy_desk.json"))
    feed["strategies"].pop(OLD, None)
    feed["strategies"] = {ID: json.load(open(os.path.join(SITE, "desk_entry.json"))), **{k: v for k, v in feed["strategies"].items() if k != ID}}
    changes["data/strategy_desk.json"] = (json.dumps(feed, indent=1, ensure_ascii=False), "application/json")
    if dry:
        for k, (body, _) in changes.items():
            p = os.path.join(PATCHED, k)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(body)
        print("dry run: wrote", list(changes), "to", PATCHED)
        return
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for k, (body, ctype) in changes.items():
        try:
            s3.copy_object(Bucket=BUCKET, CopySource={"Bucket": BUCKET, "Key": ROOT + k}, Key=f"veerock-site/backups/{ts}-veerock-site-static-{k.replace('/', '-')}")
            print("backed up", k)
        except s3.exceptions.ClientError:
            print("new file", k)
        s3.put_object(Bucket=BUCKET, Key=ROOT + k, Body=body.encode("utf-8"), ContentType=ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""),
                      CacheControl="public, max-age=60, must-revalidate")
        print("uploaded", k)
    paths = ["/", "/index.html", "/strategies/*", "/Strategies/LoopedBasis/*", "/data/strategy_desk.json"]
    inv = session().client("cloudfront").create_invalidation(DistributionId=DIST, InvalidationBatch={
        "Paths": {"Quantity": len(paths), "Items": paths}, "CallerReference": f"loopedbasis-{ts}-{time.time()}"})
    print("invalidation", inv["Invalidation"]["Id"], "| backups prefix", f"veerock-site/backups/{ts}-")


if __name__ == "__main__":
    main()
