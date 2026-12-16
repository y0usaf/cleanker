#!/usr/bin/env python3
import argparse, ast, bisect, collections, fnmatch, functools, json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

SKIP_DIRS = {".git","node_modules","target","dist","build","result",".direnv","vendor","ref","corpus",
             "third_party","uv-cache",".venv","venv",".cache",".dioxus","engine-reference","subprojects"}
OWN_OWNERS = {"y0usaf","sylvarant-ai","Inscendai","thepresciencecompany","shodown96"}
LANG_OF_EXT = {"py":"Python","pyi":"Python","rs":"Rust","ts":"TypeScript","tsx":"Tsx","js":"JavaScript",
  "jsx":"JavaScript","mjs":"JavaScript","cjs":"JavaScript","go":"Go","nix":"Nix","lua":"Lua","c":"C","h":"C",
  "cpp":"Cpp","cc":"Cpp","hpp":"Cpp","cxx":"Cpp","cs":"CSharp","zig":"Zig","sh":"Bash","bash":"Bash","rb":"Ruby",
  "swift":"Swift","kt":"Kotlin","java":"Java","scala":"Scala","ex":"Elixir","exs":"Elixir","hs":"Haskell","php":"Php","dart":"Dart",
  "css":"Css","html":"Html","htm":"Html","yml":"Yaml","yaml":"Yaml",
  "luin":"Lisp","lisp":"CommonLisp","lsp":"CommonLisp","scm":"CommonLisp","clj":"Lisp","cljs":"Lisp","el":"Lisp",
  "luau":"Luau","toml":"Toml","glsl":"Glsl","vert":"Glsl","frag":"Glsl","comp":"Glsl","geom":"Glsl",
  "tesc":"Glsl","tese":"Glsl","wgsl":"Wgsl","ps1":"PowerShell","psm1":"PowerShell","psd1":"PowerShell",
  "sql":"Sql","zsh":"Zsh","fish":"Fish","scss":"Scss","xml":"Xml","proto":"Proto","mk":"Makefile",
  "dockerfile":"Dockerfile","tf":"Hcl","hcl":"Hcl","jsonc":"Jsonc"}
BASENAME_LANG = {"makefile":"Makefile","dockerfile":"Dockerfile"}
KINDS = {"Rust":["line_comment","block_comment"],"Java":["line_comment","block_comment"],
         "Kotlin":["line_comment","multiline_comment"],"Swift":["comment","multiline_comment"],
         "Scala":["comment","block_comment"],"Dart":["comment"]}
LEX = {
  "Lisp": {"line": (b";",), "blocks": ((b"#|", b"|#", True),), "strings": ((b'"', b'"', b"\\", False, True),), "char": (b"#\\",)},
  "CommonLisp": {"line": (b";",), "blocks": ((b"#|", b"|#", True),), "strings": ((b'"', b'"', b"\\", False, True), (b"|", b"|", b"\\", False, True)), "char": (b"#\\",)},
  "Luau": {"line": (b"--",), "strings": ((b'"', b'"', b"\\", False, True), (b"'", b"'", b"\\", False, True), (b"`", b"`", b"\\", False, True)), "long_bracket": True},
  "Toml": {"line": (b"#",), "strings": ((b'"""', b'"""', b"\\", False, True), (b"'''", b"'''", b"", False, True), (b'"', b'"', b"\\", False, False), (b"'", b"'", b"", False, False))},
  "Glsl": {"line": (b"//",), "blocks": ((b"/*", b"*/", False),), "strings": ((b'"', b'"', b"\\", False, False),)},
  "Wgsl": {"line": (b"//",), "blocks": ((b"/*", b"*/", True),), "strings": ((b'"', b'"', b"\\", False, False),)},
  "PowerShell": {"line": (b"#",), "blocks": ((b"<#", b"#>", False),), "strings": ((b'"', b'"', b"`", False, True), (b"'", b"'", b"", True, True)), "here": ((b"@'", b"'@"), (b'@"', b'"@'))},
  "Sql": {"line": (b"--",), "blocks": ((b"/*", b"*/", False),), "strings": ((b"'", b"'", b"", True, True), (b'"', b'"', b"", True, True)), "dollar": True},
  "Zsh": {"line": (b"#",), "strings": ((b"$'", b"'", b"\\", False, True), (b'"', b'"', b"\\", False, True), (b"'", b"'", b"", False, True)), "hash_word": True, "heredoc": True},
  "Fish": {"line": (b"#",), "strings": ((b'"', b'"', b"\\", False, True), (b"'", b"'", b"\\", False, True)), "hash_word": True, "heredoc": True},
  "Scss": {"line": (b"//",), "blocks": ((b"/*", b"*/", False),), "strings": ((b'"', b'"', b"\\", False, True), (b"'", b"'", b"\\", False, True)), "url": True},
  "Xml": {"blocks": ((b"<!--", b"-->", False),), "cdata": (b"<![CDATA[", b"]]>")},
  "Proto": {"line": (b"//",), "blocks": ((b"/*", b"*/", False),), "strings": ((b'"', b'"', b"\\", False, False), (b"'", b"'", b"\\", False, False))},
  "Makefile": {"line": (b"#",), "strings": ((b'"', b'"', b"\\", False, False), (b"'", b"'", b"\\", False, False)), "tabs_recipe": True, "escape": b"\\"},
  "Dockerfile": {"line": (b"#",), "line_start_only": True},
  "Hcl": {"line": (b"#", b"//"), "blocks": ((b"/*", b"*/", False),), "strings": ((b'"', b'"', b"\\", False, False),), "heredoc": True},
  "Jsonc": {"line": (b"//",), "blocks": ((b"/*", b"*/", False),), "strings": ((b'"', b'"', b"\\", False, False),)},
  "Zig": {"line": (b"//",), "strings": ((b'"', b'"', b"\\", False, True), (b"'", b"'", b"\\", False, True)), "line_strings": (b"\\\\",)},
}
SG_LANGS = set(LANG_OF_EXT.values()) - set(LEX)
def lang_of(rel):
    base = rel.rsplit("/",1)[-1]
    return BASENAME_LANG.get(base.lower()) or LANG_OF_EXT.get(ext_of(rel))
DIRECTIVE = [
  r"^#!", r"^//go:", r"^//\+build", r"^#\s*type:", r"^#\s*noqa", r"^#\s*fmt:", r"^#\s*isort:",
  r"^#\s*pyright:", r"^#\s*mypy:", r"coding[:=]", r"^#\s*pylint:", r"^#\s*pragma:",
  r"@ts-expect-error", r"@ts-ignore", r"@ts-nocheck", r"@ts-check", r"eslint", r"biome-ignore",
  r"prettier-ignore", r"@__PURE__", r"///\s*<reference", r"SPDX-License-Identifier", r"shellcheck",
  r"^#\s*strictix:", r"nolint", r"no cover", r"@jsxImportSource", r"@jsxRuntime",
  r"^//\s*SAFETY", r"^---@", r"istanbul ignore", r"c8 ignore", r"v8 ignore", r"jscpd:ignore",
  r"noinspection", r"@flow", r"fallthrough", r"^//\s*@vitest-environment", r"rome-ignore",
  r"@vite-ignore", r"webpack[A-Z][A-Za-z]*\s*:", r"turbopackIgnore",
  r"@jest-environment", r"Copyright \(c\)", r"Copyright \d{4}", r"Permission is hereby granted",
  r"Apache License", r"MIT License", r"Licensed under", r"@generated", r"(?i:do not edit)",
  r"^#\s*renovate:", r"^#\s*yamllint", r"^#\s*yaml-language-server", r"^#\s*editorconfig",
  r"<!--\s*prettier-", r"<!--\s*markdownlint", r"<!--\s*htmlhint", r"<!--\s*cspell",
  r"<!--#include", r"<!--\s*keep", r"^//\s*==/?UserScript==",
  r"@(?:type|typedef|template|satisfies|callback|enum|import|overload)\b", r"@(?:param|returns?)\s*\{",
  r"^//\s*@(name|namespace|version|description|author|license|match|exclude-match|include|exclude|grant|connect|require|resource|icon|run-at|noframes|inject-into|sandbox|unwrap|downloadURL|updateURL|homepageURL|homepage|supportURL|source|website|tag|minGMVer|minFFVer|iconURL|icon64|icon64URL|defaulticon|compatible|antifeature|webRequest|top-level-await)(:[\w-]+)?(\s|$)",
  r"^#\s*ruff:", r"clippy::", r"rustfmt::|^//\s*rustfmt", r"^#(?:version|pragma|extension|define)\b",
  r"^#\s*(?:syntax|escape|check)=", r"--!\s*(?:strict|native|nocheck)\b", r"^;\s*(?:recipe-fp\b|nixpkgs:)",
]
KEEP_MD = [r"^README(\.|$)", r"^README$", r"^AGENTS\.md$"]
LEGAL_MD = [r"^LICEN[CS]E", r"^NOTICE", r"^PROVENANCE", r"^THIRD_PARTY"]
_ag = None
def ag():
    global _ag
    if _ag and os.path.exists(_ag): return _ag
    found = shutil.which("ast-grep")
    if found:
        _ag = found; return _ag
    os.makedirs(BINS, exist_ok=True)
    cache = os.path.join(BINS, "ast-grep.path")
    link = os.path.join(BINS, "ast-grep-root")
    if os.path.exists(cache):
        path = open(cache).read().strip()
        if os.path.exists(path): _ag = path; return _ag
    subprocess.run(["nix","build","--out-link",link,"nixpkgs#ast-grep"], capture_output=True)
    path = os.path.join(link, "bin", "ast-grep")
    if not os.path.exists(path):
        raise SystemExit("cleanker: ast-grep not found on PATH and nixpkgs#ast-grep would not build")
    open(cache,"w").write(path)
    _ag = path
    return _ag

def sh(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)

def git(repo, *args):
    return sh(["git","-C",repo,*args])

@functools.lru_cache(maxsize=512)
def common_dir(repo):
    p = git(repo,"rev-parse","--path-format=absolute","--git-common-dir")
    return p.stdout.strip() or repo

@functools.lru_cache(maxsize=512)
def remotes(repo):
    out = {}
    for line in git(repo,"remote","-v").stdout.splitlines():
        if "\t" not in line: continue
        name, right = line.split("\t",1)
        out.setdefault(name.strip(), right.split(" (",1)[0])
    return out

def discover(root):
    gitdirs = [x for x in sh(["find",root,"-maxdepth","6","-name",".git","-not","-path","*/.git/*","-print0"]).stdout.split("\0") if x]
    groups = {}
    for g in gitdirs:
        d = os.path.dirname(g)
        if any(part in SKIP_DIRS for part in d.split(os.sep)): continue
        rel = os.path.relpath(d, root)
        if any(part.startswith(".") for part in rel.split(os.sep)): continue
        groups.setdefault(common_dir(d), []).append((d, rel))
    repos = []
    for cd, members in groups.items():
        members.sort(key=lambda x: (os.path.isdir(os.path.join(x[0], ".git")) is False,
                                    x[1].startswith("sandbox/"), len(x[1])))
        d, rel = members[0]
        remote = remotes(d).get("origin","")
        m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?$", remote)
        owner = m.group(1) if m else ""
        repos.append({"path":d,"common":cd,"remote":remote,"owner":owner,
                      "clones":[x[0] for x in members[1:]],
                      "zone": rel.split(os.sep)[0],
                      "owned": owner in OWN_OWNERS or (owner == "" and rel.split(os.sep)[0] in {"developing","maintaining"})})
    return repos

@functools.lru_cache(maxsize=256)
def tracked(repo):
    p = git(repo,"ls-files","-z","--cached","--others","--exclude-standard")
    return tuple(f for f in p.stdout.split("\0") if f)

def lang_files(repo, exclude=()):
    out = collections.defaultdict(list)
    for rel in tracked(repo):
        if any(part in SKIP_DIRS for part in rel.split("/")): continue
        if exclude and ignored(exclude, rel): continue
        l = lang_of(rel)
        if l: out[l].append(os.path.join(repo,rel))
    return out

def rule(lang, kinds=None, inside=None, rid="c"):
    ks = kinds or KINDS.get(lang,["comment"])
    body = "  any:\n" + "".join("    - kind: %s\n" % k for k in ks)
    if inside:
        body = "  all:\n    - kind: %s\n    - inside:\n        kind: %s\n        stopBy: end\n" % (ks[0], inside)
    return "id: %s\nlanguage: %s\nrule:\n%s" % (rid, lang, body)

def chunks(files, limit=800, budget=400_000):
    batch, size = [], 0
    for f in files:
        if batch and (len(batch) >= limit or size + len(f) > budget):
            yield batch; batch, size = [], 0
        batch.append(f); size += len(f) + 1
    if batch: yield batch

def worker_count():
    return max(1, min(8, os.cpu_count() or 4))

def json_nodes(stdout):
    if not stdout.strip(): return []
    try:
        data = json.loads(stdout)
        if isinstance(data, list): return data
    except ValueError:
        pass
    out = []
    for line in stdout.splitlines():
        if '"ruleId"' in line:
            try: out.append(json.loads(line))
            except ValueError: pass
    return out

def scan_chunk(files, lang, kinds=None, inside=None):
    if not files: return []
    p = sh([ag(),"scan","--inline-rules",rule(lang,kinds,inside),"--json=compact",*files])
    if p.returncode != 0 and not p.stdout.strip():
        print("cleanker: ast-grep failed for %s (%s)" % (lang, (p.stderr or "").strip().splitlines()[:1]), file=sys.stderr)
    return json_nodes(p.stdout)

def scan(files, lang, kinds=None, inside=None):
    if not files: return []
    out = []
    for part in chunks(files):
        out.extend(scan_chunk(part, lang, kinds, inside))
    return out

def lex_node(path, data, s, e):
    return {"file": path, "text": data[s:e].decode("utf-8", "replace"),
            "range": {"byteOffset": {"start": s, "end": e}}}

def long_bracket(data, i):
    if i >= len(data) or data[i] != 91: return None
    j = i + 1
    while j < len(data) and data[j] == 61: j += 1
    if j < len(data) and data[j] == 91: return j - i - 1, j + 1
    return None

def skip_long(data, level, start):
    close = b"]" + b"=" * level + b"]"
    k = data.find(close, start)
    return len(data) if k < 0 else k + len(close)

def skip_block(data, i, op, cl, nested):
    n = len(data); j = i + len(op); depth = 1
    while j < n:
        if nested and data.startswith(op, j):
            depth += 1; j += len(op); continue
        if data.startswith(cl, j):
            depth -= 1; j += len(cl)
            if depth == 0: return j
            continue
        j += 1
    return n

def skip_string(data, i, op, cl, esc, dbl, multi):
    n = len(data); j = i + len(op)
    while j < n:
        c = data[j]
        if not multi and c in (10, 13): return j
        if esc and data.startswith(esc, j):
            j += len(esc) + 1; continue
        if data.startswith(cl, j):
            if dbl and data.startswith(cl, j + len(cl)):
                j += 2 * len(cl); continue
            if len(cl) == 3 and cl[0] == cl[1] == cl[2]:
                while j < n and data[j] == cl[0]: j += 1
                return j
            return j + len(cl)
        j += 1
    return n

def skip_here(data, i, op, cl):
    n = len(data); j = i + len(op)
    if j < n and data[j] == 13: j += 1
    if j >= n or data[j] != 10: return None
    line = j + 1
    while line <= n:
        if data.startswith(cl, line): return line + len(cl)
        nl = data.find(b"\n", line)
        if nl < 0: return n
        line = nl + 1
    return n

def skip_heredoc(data, i):
    n = len(data); j = i + 2; strip_tabs = False
    if j < n and data[j] == 45: strip_tabs = True; j += 1
    k = j
    while k < n and data[k] not in (10, 13, 32, 9): k += 1
    marker = data[j:k]
    if not marker: return None
    if len(marker) >= 2 and marker[:1] in (39, 34) and marker[-1:] == marker[:1]:
        marker = marker[1:-1]
    if not marker or any(ch in marker for ch in (10, 13, 32, 9, 39, 34)): return None
    if data.find(b"\n", k) < 0: return None
    line = data.find(b"\n", k) + 1
    while line <= n:
        end = data.find(b"\n", line)
        eol = n if end < 0 else end
        content = data[line:eol]
        if content.endswith(b"\r"): content = content[:-1]
        cand = content.lstrip(b" \t") if strip_tabs else content
        if cand == marker: return line + len(content)
        if end < 0: break
        line = end + 1
    return n

def skip_parens(data, i):
    n = len(data); j = i; depth = 0
    while j < n:
        c = data[j]
        if c in (34, 39):
            q = c; j += 1
            while j < n and data[j] != q:
                j += 2 if data[j] == 92 else 1
            j += 1; continue
        if c == 40: depth += 1
        elif c == 41:
            depth -= 1
            if depth == 0: return j + 1
        j += 1
    return n

def dollar_tag(data, i):
    n = len(data); j = i + 1
    if j < n and data[j] == 36: return j + 1
    if j >= n or not (data[j] == 95 or 65 <= data[j] <= 90 or 97 <= data[j] <= 122): return None
    j += 1
    while j < n and (data[j] == 95 or 48 <= data[j] <= 57 or 65 <= data[j] <= 90 or 97 <= data[j] <= 122): j += 1
    if j < n and data[j] == 36: return j + 1
    return None

def _build_lex_meta(cfg):
    markers = tuple(cfg.get("line", ())) + tuple(op for op, _, _ in cfg.get("blocks", ()))
    first = set()
    for m in markers: first.add(m[0])
    for op, _, _, _, _ in cfg.get("strings", ()): first.add(op[0])
    for op, _ in cfg.get("here", ()): first.add(op[0])
    for ch in cfg.get("char", ()): first.add(ch[0])
    for ls in cfg.get("line_strings", ()): first.add(ls[0])
    if cfg.get("escape"): first.add(cfg["escape"][0])
    if cfg.get("cdata"): first.add(cfg["cdata"][0][0])
    if cfg.get("heredoc"): first.add(60)
    if cfg.get("long_bracket"): first.add(91)
    if cfg.get("dollar"): first.add(36)
    if cfg.get("url"): first.update((85, 117))
    if cfg.get("tabs_recipe"): first.add(9)
    jump = re.compile(b"[" + re.escape(bytes(sorted(first))) + b"]") if first else None
    return markers, jump

LEX_META = {k: _build_lex_meta(v) for k, v in LEX.items()}

def lex_data(data, cfg, path, meta=None):
    markers, jump = meta if meta is not None else _build_lex_meta(cfg)
    if not markers or not any(m in data for m in markers): return []
    out = []; n = len(data); i = 0
    line_pref = cfg.get("line", ())
    blocks = cfg.get("blocks", ())
    strings = cfg.get("strings", ())
    here = cfg.get("here", ())
    chars = cfg.get("char", ())
    line_strings = cfg.get("line_strings", ())
    escape = cfg.get("escape")
    tabs_recipe = cfg.get("tabs_recipe")
    line_start_only = cfg.get("line_start_only")
    hash_word = cfg.get("hash_word")
    boundary = b" \t\r\n;|&()<>`"
    cdata = cfg.get("cdata")
    recipe_cont = False
    while i < n:
        if not recipe_cont and jump is not None:
            m = jump.search(data, i)
            if not m: break
            i = m.start()
        c = data[i]
        if tabs_recipe and (recipe_cont or (c == 9 and (i == 0 or data[i-1] == 10))):
            nl = data.find(b"\n", i)
            end = n if nl < 0 else nl
            tail = end - 1 if end > i and data[end-1] == 13 else end
            recipe_cont = tail > i and data[tail-1] == 92
            if nl < 0: break
            i = nl + 1; continue
        if cfg.get("heredoc") and data.startswith(b"<<", i) and data[i+2:i+3] != b"<":
            h = skip_heredoc(data, i)
            if h is not None: i = h; continue
        if here:
            hit = False
            for op, cl in here:
                if data.startswith(op, i):
                    h = skip_here(data, i, op, cl)
                    if h is not None:
                        i = h; hit = True; break
            if hit: continue
        if chars:
            hit = False
            for p in chars:
                if data.startswith(p, i):
                    i += len(p) + (1 if i + len(p) < n else 0); hit = True; break
            if hit: continue
        if line_strings:
            hit = False
            for p in line_strings:
                if data.startswith(p, i):
                    nl = data.find(b"\n", i)
                    i = n if nl < 0 else nl; hit = True; break
            if hit: continue
        if cfg.get("long_bracket") and data.startswith(b"--", i):
            lb = long_bracket(data, i + 2)
            if lb is not None:
                s = i; i = skip_long(data, lb[0], lb[1])
                out.append(lex_node(path, data, s, i)); continue
        if cfg.get("long_bracket") and c == 91:
            lb = long_bracket(data, i)
            if lb is not None:
                i = skip_long(data, lb[0], lb[1]); continue
        if cdata and data.startswith(cdata[0], i):
            k = data.find(cdata[1], i + len(cdata[0]))
            i = n if k < 0 else k + len(cdata[1]); continue
        if cfg.get("dollar") and c == 36:
            te = dollar_tag(data, i)
            if te is not None:
                tag = data[i:te]
                k = data.find(tag, te)
                i = n if k < 0 else k + len(tag); continue
        if cfg.get("url") and (c in (85, 117)) and data[i:i+4].lower() == b"url(":
            i = skip_parens(data, i + 3); continue
        if escape and data.startswith(escape, i):
            i += len(escape) + 1; continue
        if strings:
            hit = False
            for op, cl, esc, dbl, multi in strings:
                if data.startswith(op, i):
                    i = skip_string(data, i, op, cl, esc, dbl, multi); hit = True; break
            if hit: continue
        if blocks:
            hit = False
            for op, cl, nested in blocks:
                if data.startswith(op, i):
                    s = i; i = skip_block(data, i, op, cl, nested)
                    out.append(lex_node(path, data, s, i)); hit = True; break
            if hit: continue
        if line_pref:
            hit = False
            for p in line_pref:
                if not data.startswith(p, i): continue
                if line_start_only:
                    bol = data.rfind(b"\n", 0, i) + 1
                    if data[bol:i].strip(b" \t\r"): continue
                if hash_word and p == b"#" and i > 0 and data[i-1] not in boundary: continue
                nl = data.find(b"\n", i + len(p))
                j = n if nl < 0 else (nl - 1 if nl > i + len(p) and data[nl-1] == 13 else nl)
                out.append(lex_node(path, data, i, j)); i = j; hit = True; break
            if hit: continue
        i += 1
    return out

def lex_file(path, lang):
    try:
        with open(path, "rb") as fh: data = fh.read()
    except OSError:
        return []
    return lex_data(data, LEX[lang], path, LEX_META[lang])

def py_docs(files):
    out = {}
    for f in files:
        try:
            with open(f, "rb") as fh: data = fh.read()
            tree = ast.parse(data)
        except (OSError, SyntaxError, ValueError):
            continue
        starts, off, nodes = [0], 0, []
        for line in data.split(b"\n"):
            off += len(line) + 1; starts.append(off)
        reads_doc = b"__doc__" in data and any(isinstance(x, ast.Name) and x.id == "__doc__" for x in ast.walk(tree))
        stack = [tree]
        while stack:
            n = stack.pop()
            if not isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)): continue
            stack.extend(ast.iter_child_nodes(n))
            if not n.body: continue
            if isinstance(n, ast.Module) and reads_doc: continue
            d = n.body[0]
            if not (isinstance(d, ast.Expr) and isinstance(d.value, ast.Constant) and isinstance(d.value.value, str)): continue
            s = starts[d.lineno - 1] + d.col_offset
            e = starts[d.end_lineno - 1] + d.end_col_offset
            rep = "pass" if len(n.body) == 1 else ""
            if not rep:
                m = re.match(rb"[ \t]*;[ \t]*", data[e:])
                if m: e += m.end()
            nodes.append({"file": f, "text": data[s:e].decode("utf-8", "replace"),
                          "range": {"byteOffset": {"start": s, "end": e}},
                          "doc": True, "replace": rep})
        if nodes: out[f] = nodes
    return out

def scan_sg_batch(files, langs):
    rules = []
    for lang in langs:
        rules.append(rule(lang, rid="c"))
        rules.append("id: e\nlanguage: %s\nrule:\n  kind: ERROR\n" % lang)
        if lang == "Tsx":
            rules.append("id: j\nlanguage: %s\nrule:\n  kind: jsx_expression\n" % lang)
    p = sh([ag(),"scan","--inline-rules","\n---\n".join(rules),"--json=compact",*files])
    if p.returncode != 0 and not p.stdout.strip():
        print("cleanker: ast-grep failed (%s)" % ((p.stderr or "").strip().splitlines()[:1],), file=sys.stderr)
    return json_nodes(p.stdout)

def scan_all(by_lang):
    out = collections.defaultdict(list)
    errs = collections.Counter()
    containers = collections.defaultdict(list)
    langs = [k for k, v in by_lang.items() if v]
    if not langs: return out, errs, containers
    sg_files, sg_langs = [], []
    lex_jobs, py_files, embed_jobs = [], [], []
    for lang in langs:
        files = by_lang[lang]
        if lang in SG_LANGS:
            sg_langs.append(lang)
            sg_files.extend(files)
        if lang in LEX:
            for part in chunks(files, 64, 200_000): lex_jobs.append((lang, part))
        if lang == "Python":
            py_files.extend(files)
        if lang in EMBED:
            embed_jobs.append((lang, files))
    jobs = []
    if sg_files or embed_jobs: ag()
    if sg_files:
        for part in chunks(sg_files, 800, 400_000):
            part_langs = sorted({lang_of(f) for f in part if lang_of(f) in SG_LANGS})
            jobs.append(("sg", part_langs, part))
    for lang, part in lex_jobs: jobs.append(("lex", lang, part))
    if py_files: jobs.append(("py", "Python", py_files))
    for lang, files in embed_jobs: jobs.append(("embed", lang, files))
    def run(job):
        kind, lang, part = job
        if kind == "sg": return kind, scan_sg_batch(part, lang)
        if kind == "lex":
            res = []
            for f in part: res.extend(lex_file(f, lang))
            return kind, res
        if kind == "py": return kind, py_docs(part)
        return kind, embedded(part, lang)
    if len(jobs) == 1:
        results = [run(jobs[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(worker_count(), len(jobs))) as ex:
            results = [fut.result() for fut in [ex.submit(run, job) for job in jobs]]
    for kind, res in results:
        if kind == "sg":
            for n in res:
                rid = n["ruleId"]; f = n["file"]
                if rid == "e": errs[f] += 1
                elif rid == "j": containers[f].append(n)
                else: out[f].append(n)
        elif kind == "lex":
            for n in res: out[n["file"]].append(n)
        elif kind == "py":
            for f, ns in res.items(): out[f].extend(ns)
        else:
            for n in res: out[n["file"]].append(n)
    for f, ns in out.items():
        seen, dedup = set(), []
        for n in sorted(ns, key=lambda x: (x["range"]["byteOffset"]["start"], -x["range"]["byteOffset"]["end"], 0 if x.get("doc") else 1)):
            span = (n["range"]["byteOffset"]["start"], n["range"]["byteOffset"]["end"])
            if span in seen: continue
            seen.add(span)
            dedup.append(n)
        out[f] = dedup
    return out, errs, containers

EMBED = {"Html": [("JavaScript","script_element","js"), ("Css","style_element","css")]}

def embedded(files, lang):
    out = []
    for sub, host, ext in EMBED.get(lang, []):
        hosts = scan(files, lang, ["raw_text"], inside=host)
        for h in hosts:
            data = h["text"].encode()
            fd, tmp = tempfile.mkstemp(suffix="." + ext)
            os.close(fd)
            with open(tmp,"wb") as fh: fh.write(data)
            base = h["range"]["byteOffset"]["start"]
            for n in scan([tmp], sub):
                out.append({"file": h["file"], "text": n["text"],
                            "range": {"byteOffset": {"start": base + n["range"]["byteOffset"]["start"],
                                                     "end": base + n["range"]["byteOffset"]["end"]},
                                      "start": {"line": 0}, "end": {"line": 0}}})
            os.unlink(tmp)
    return out

KEEP_RE = re.compile("|".join("(?:%s)" % p for p in DIRECTIVE), re.M)

@functools.lru_cache(maxsize=8192)
def classified(text):
    if KEEP_RE.search(text.strip()): return "keep"
    return "drop"

def md_policy(rel):
    base = rel.rsplit("/",1)[-1]
    for p in KEEP_MD:
        if re.search(p, base): return "keep"
    for p in LEGAL_MD:
        if re.search(p, base): return "legal"
    return "drop"

def strip_src(src, nodes, containers=()):
    data = src.encode()
    lines = data.split(b"\n")
    starts, off = [], 0
    for l in lines:
        starts.append(off); off += len(l) + 1
    def span(s, e):
        return bisect.bisect_right(starts, s) - 1, bisect.bisect_right(starts, e) - 1
    def line_end(k):
        return starts[k] + len(lines[k])
    cuts = collections.defaultdict(list)
    dropped = set()
    uniq = sorted(nodes, key=lambda x: (x["range"]["byteOffset"]["start"], -x["range"]["byteOffset"]["end"]))
    verdict = {id(n): classified(n["text"]) for n in uniq}
    kept = [(n["range"]["byteOffset"]["start"], n["range"]["byteOffset"]["end"])
            for n in uniq if verdict[id(n)] == "keep"]
    drops = [(n["range"]["byteOffset"]["start"], n["range"]["byteOffset"]["end"])
             for n in uniq if verdict[id(n)] == "drop"]
    covered = []
    for n in uniq:
        if verdict[id(n)] == "keep": continue
        s = n["range"]["byteOffset"]["start"]; e = n["range"]["byteOffset"]["end"]
        if any(a <= s and e <= b for a, b in covered): continue
        inner = [c for c in containers
                 if c["range"]["byteOffset"]["start"] <= s and e <= c["range"]["byteOffset"]["end"]]
        if inner:
            c = min(inner, key=lambda k: k["range"]["byteOffset"]["end"] - k["range"]["byteOffset"]["start"])
            cs0, ce0 = c["range"]["byteOffset"]["start"], c["range"]["byteOffset"]["end"]
            if not any(cs0 <= a and b <= ce0 for a, b in kept):
                rem, pos = [], cs0
                for a, b in sorted(drops):
                    if cs0 <= a and b <= ce0:
                        if a > pos: rem.append(data[pos:a])
                        pos = max(pos, b)
                if pos < ce0: rem.append(data[pos:ce0])
                if b"".join(rem).replace(b"{", b"").replace(b"}", b"").strip() == b"":
                    s, e = cs0, ce0
        if any(not (e <= a or b <= s) for a, b in covered): continue
        covered.append((s, e))
        rep = (n.get("replace") or "").encode()
        if not rep:
            while e > s and data[e - 1] in (10, 13): e -= 1
        i, j = span(s, e)
        if rep:
            if i == j:
                cuts[i].append((s - starts[i], e - starts[i], rep))
            else:
                tail = data[e:line_end(j)]
                cuts[i].append((s - starts[i], len(lines[i]), rep + (tail if tail.strip() else b"")))
                dropped.update(range(i + 1, j + 1))
            continue
        if i == j and data[starts[i]:s].strip() == b"" and data[e:line_end(i)].strip() == b"":
            dropped.add(i); continue
        if i < j and data[starts[i]:s].strip() == b"" and data[e:line_end(j)].strip() == b"":
            dropped.update(range(i, j + 1)); continue
        if i < j and data[starts[i]:s].strip() == b"" and data[e:line_end(j)].strip() != b"":
            dropped.update(range(i, j))
            cuts[j].append((0, e - starts[j], data[starts[i]:s]))
            continue
        k = i
        while k <= j:
            lo = s if k == i else starts[k]
            hi = e if k == j else line_end(k)
            if k < j and lo == starts[k] and hi == line_end(k):
                dropped.add(k)
            else:
                cuts[k].append((lo - starts[k], hi - starts[k], b""))
            k += 1
    out, after_drop = [], False
    for i, l in enumerate(lines):
        if i in dropped:
            after_drop = True; continue
        if i in cuts:
            for a, b, rep in sorted(cuts[i], reverse=True):
                a = max(0, a); b = min(len(l), b)
                left = l[:a]; right = l[b:]
                if rep:
                    l = left + rep + right
                elif left.rstrip() and right.lstrip():
                    l = left + (b"" if left.endswith((b" ", b"\t")) or right.startswith((b" ", b"\t")) else b" ") + right
                else:
                    l = left + right
            cr = b"\r" if lines[i].endswith(b"\r") else b""
            l = l.rstrip() + cr
        if after_drop and l.strip() == b"" and out and out[-1].strip() == b"":
            after_drop = False; continue
        if l.strip(): after_drop = False
        out.append(l)
    return b"\n".join(out).decode()

BINS = "/tmp/cleanker/bins"
def tool(name, attr):
    found = shutil.which(name)
    if found: return found
    os.makedirs(BINS, exist_ok=True)
    cache = os.path.join(BINS, name)
    if os.path.exists(cache):
        root = open(cache).read().strip()
        for cand in (os.path.join(root,"bin",name), os.path.join(root,name)):
            if os.path.exists(cand): return cand
    p = subprocess.run(["nix","build","--no-link","--print-out-paths",attr], capture_output=True, text=True)
    if p.returncode != 0: return None
    root = p.stdout.strip()
    open(cache,"w").write(root)
    for cand in (os.path.join(root,"bin",name), os.path.join(root,name)):
        if os.path.exists(cand): return cand
    return None

def fmt_cmd(repo, lang, path):
    if lang == "Rust":
        t = tool("rustfmt","nixpkgs#rustfmt")
        return [t,"--edition","2021",path] if t else None
    if lang in {"TypeScript","Tsx","JavaScript"}:
        t = tool("biome","nixpkgs#biome")
        return [t,"format","--write",path] if t else None
    if lang == "Nix":
        t = tool("nixfmt","nixpkgs#nixfmt")
        return [t,path] if t else None
    if lang == "Python":
        t = tool("ruff","nixpkgs#ruff")
        return [t,"format","--quiet",path] if t else None
    return None

@functools.lru_cache(maxsize=256)
def tree_entries(repo, sha):
    p = subprocess.run(["git","-C",repo,"ls-tree","-r","-l","-z",sha], capture_output=True)
    if p.returncode != 0: return {}
    out = {}
    for rec in p.stdout.split(b"\0"):
        if not rec or b"\t" not in rec: continue
        meta, path_b = rec.split(b"\t", 1)
        parts = meta.decode("utf-8", "replace").split()
        if len(parts) < 4: continue
        mode, kind, oid, size_s = parts[0], parts[1], parts[2], parts[3]
        if kind != "blob" or mode == "120000": continue
        try: size = int(size_s)
        except ValueError: continue
        out[path_b.decode("utf-8", "replace")] = (oid, size)
    return out

@functools.lru_cache(maxsize=256)
def tree_paths(repo, sha):
    p = subprocess.run(["git","-C",repo,"ls-tree","-r","--name-only","-z",sha], capture_output=True)
    if p.returncode != 0: return frozenset()
    return frozenset(x.decode("utf-8", "replace") for x in p.stdout.split(b"\0") if x)

def batch_objects(repo, names):
    if not names: return {}
    uniq = list(dict.fromkeys(names))
    p = subprocess.run(["git","-C",repo,"cat-file","--batch"],
                       input=("\n".join(uniq) + "\n").encode(), capture_output=True)
    if p.returncode != 0: return {}
    raw, pos, out = p.stdout, 0, {}
    for name in uniq:
        nl = raw.find(b"\n", pos)
        if nl < 0: break
        hdr = raw[pos:nl].decode("utf-8", "replace")
        pos = nl + 1
        if hdr.endswith(" missing"): continue
        parts = hdr.rsplit(" ", 2)
        if len(parts) != 3: break
        kind, size = parts[1], int(parts[2])
        body = raw[pos:pos + size]
        pos += size + 1
        if kind == "blob": out[name] = body
    return out

def corpus(top, files, blobs=None):
    parts = []
    for f in files:
        if f.lower().endswith((".md",".mdx")): continue
        if any(x in SKIP_DIRS for x in f.split("/")): continue
        if blobs is not None:
            if f in blobs and len(blobs[f]) <= 2_000_000: parts.append(blobs[f])
            continue
        p = os.path.join(top, f)
        try:
            if os.path.islink(p) or os.path.getsize(p) > 2_000_000: continue
            with open(p, "rb") as fh: parts.append(fh.read())
        except OSError: continue
    return b"\n".join(parts)

def refs_in(rel, blob):
    return rel.encode() in blob or os.path.basename(rel).encode() in blob

def ref_texts(repo):
    out = []
    for f in tracked(repo):
        if f.lower().endswith((".md",".mdx")): continue
        if any(x in SKIP_DIRS for x in f.split("/")): continue
        p = os.path.join(repo, f)
        try:
            if os.path.getsize(p) > 2_000_000: continue
            out.append((f, open(p, encoding="utf-8", errors="ignore").read()))
        except OSError: continue
    return out

def refs_to(repo, rel, texts=None):
    hits = []
    for f, t in (texts if texts is not None else ref_texts(repo)):
        if rel in t or rel.rsplit("/",1)[-1] in t:
            hits.append((f, "exact" if rel in t else "basename"))
    return hits

TESTS_KEY = "cleanker.strip-tests"
TEST_DIR_NAMES = {"test","tests","testing","testdata","test-data","test_data","spec","specs","__tests__","__snapshots__","checks"}
FIXTURE_DIR_NAMES = {"fixtures","fixture","data","snapshots","__snapshots__","testdata","golden","goldens"}
CODE_EXTS = {"py","pyi","rs","go","js","ts","tsx","jsx","mjs","cjs","cs","fs","rb","lua","lisp","el","ex","exs",
             "c","h","cc","cpp","hpp","cxx","hh","sh","bash","zsh","nix","kt","swift","scala","java","php","dart","pl","r"}
DATA_EXTS = {"toml","json","yaml","yml","txt","snap","csv","tsv"}
COMMON_BASENAMES = {"mod.rs","lib.rs","main.rs","__init__.py","index.js","index.ts","index.tsx","build.rs",
                    "utils.py","utils.rs","setup.py","common.py","common.rs","helpers.py","helpers.rs","support.py"}
E2E_NAME_RE = re.compile(r"(?:^|[._-])(?:e2e|end[-_]?to[-_]?end|integration|acceptance|functional|smoke|vm|nixos)(?:[._-]|$)", re.I)
TEST_STEM_RE = re.compile(r"^(?:test_.+|[^/]*_test|[^/]*[._-](?:test|spec)|tests?)$", re.I)
TEST_PROJ_RE = re.compile(r"\.(?:tests?|specs?)$", re.I)
EXT_LANG = {"jsx":"js","ts":"js","tsx":"js","mjs":"js","cjs":"js","bash":"sh","zsh":"sh","pyi":"py","fs":"cs"}
SPAWN = {
  "py": r"subprocess\.|os\.system\(|os\.exec[lv]p?e?|os\.(?:popen|spawn\w*|fork|kill|killpg)|commands\.getoutput|platform\.system|pexpect|pty\.spawn|requests\.(?:get|post|put|delete|patch|request)|urllib\.request|http\.client|http\.server|socket\.|socketserver|HTTPServer|BaseHTTPRequestHandler|uvicorn|gunicorn|flask|FastAPI|TestClient|playwright|selenium|docker|podman|qemu",
  "rs": r"std::process::Command|process::Command|\bCommand\s*::\s*new\b|assert_cmd|Command::cargo_bin|CARGO_BIN_EXE_|escargot|duct::|reqwest|TcpStream|TcpListener|UnixListener|UdpSocket|hyper::|docker|podman|qemu",
  "go": r"os/exec|exec\.Command|httptest\.NewServer|http\.(?:Get|Post|Client|ListenAndServe)|net\.Listen|docker|podman|qemu",
  "js": r"child_process|execa\(|spawnSync\(|(?<![.\w])spawn\(|supertest|playwright|cypress|puppeteer|fetch\(|axios|createServer|listen\(",
  "cs": r"Process\.Start|ProcessStartInfo|HttpClient|WebApplicationFactory|HttpListener|TcpListener|Kestrel|Docker",
  "lisp": r"run-program|launch-program|uiop:|sb-bsd-sockets|usocket|hunchentoot",
  "nix": r"runNixOSTest|nixosTest|nixos/lib/testing",
  "zig": r"std\.process|ChildProcess|execv",
  "sh": r"(?s).",
}

def tests_on(repo, override=False):
    return bool(override) or setting(repo, TESTS_KEY).strip().lower() in {"true","1","yes","on"}

def ext_of(rel):
    base = rel.rsplit("/",1)[-1]
    return base.rsplit(".",1)[-1].lower() if "." in base else ""

def stem_of(rel):
    base = rel.rsplit("/",1)[-1]
    return base.rsplit(".",1)[0] if "." in base else base

def test_stem(stem):
    return bool(TEST_STEM_RE.match(stem) or re.match(r"^[A-Za-z0-9_.-]*Tests?$", stem))

def test_candidate(rel):
    e = ext_of(rel)
    stem = stem_of(rel)
    if e not in CODE_EXTS and e not in DATA_EXTS: return False
    deep = rel.split("/")[:-1]
    for k, seg in enumerate(deep):
        if seg.lower() not in TEST_DIR_NAMES and not TEST_PROJ_RE.search(seg): continue
        if any(s.lower() in FIXTURE_DIR_NAMES for s in deep[k+1:]): return True
    if e == "rs" and deep and deep[-1].lower() == "tests": return True
    if e in CODE_EXTS and deep and (deep[-1].lower() in TEST_DIR_NAMES or TEST_PROJ_RE.search(deep[-1])): return True
    if e in CODE_EXTS and any(seg.lower() == "__tests__" for seg in deep): return True
    return bool(e in CODE_EXTS and test_stem(stem))

def e2e_named(rel):
    if any(E2E_NAME_RE.search(seg) for seg in rel.split("/")[:-1]): return "end-to-end path"
    return "end-to-end name" if E2E_NAME_RE.search(stem_of(rel)) else ""

def spawn_hit(rel, text):
    e = ext_of(rel)
    pat = SPAWN.get(EXT_LANG.get(e, e))
    if not pat: return ""
    if re.search(pat, text, re.I):
        return "spawns a process or a server"
    return ""

def project_names(repo, commit_files=None):
    names = set()
    rels = list(commit_files.keys()) if commit_files is not None else tracked(repo)
    for rel in rels:
        base = rel.rsplit("/",1)[-1]
        if base not in {"Cargo.toml","pyproject.toml","package.json"} and not base.endswith((".csproj",".fsproj")):
            continue
        if commit_files is not None:
            text = commit_files[rel].decode("utf-8", "ignore")
        else:
            try: text = open(os.path.join(repo, rel), encoding="utf-8", errors="ignore").read()
            except OSError: continue
        m = None
        if base == "Cargo.toml":
            m = re.search(r'(?ms)^\[package\].*?^name\s*=\s*"([^"]+)"', text)
        elif base == "pyproject.toml":
            m = re.search(r'(?m)^name\s*=\s*"([^"]+)"', text)
        elif base == "package.json":
            m = re.search(r'"name"\s*:\s*"([^"]+)"', text)
        else:
            m = re.search(r"<(?:RootNamespace|AssemblyName)>([^<]+)<", text)
        if m:
            names.add(m.group(1))
            names.add(m.group(1).rsplit("/",1)[-1].replace("-", "_"))
    for rel in rels:
        parts = rel.split("/")
        if parts[-1] == "__init__.py" and len(parts) > 1: names.add(parts[-2])
        if parts[0] == "src" and len(parts) > 2: names.add(parts[1])
        if rel.endswith(".py") and len(parts[-1]) > 4:
            stem = parts[-1][:-3]
            if stem not in {"__init__", "conftest", "setup"} and not test_stem(stem): names.add(stem)
    return {n for n in names if len(n) > 1}

def internal_ref(rel, text, names):
    e = ext_of(rel)
    if e == "rs":
        if re.search(r"\buse\s+(?:crate|super|self)::", text) or re.search(r"\bmod\s+\w+\s*;", text): return True
        return any(re.search(r"\b(?:use|extern\s+crate)\s+%s\b" % re.escape(n), text) for n in names)
    if e == "py":
        if re.search(r"\bfrom\s+\.\s*import\b|\bfrom\s+\.\w+\s+import\b", text): return True
        return any(re.search(r"(?m)^\s*(?:from\s+%s(?:\.|\s+import)|import\s+%s(?:\.|\s|$))" % (re.escape(n), re.escape(n)), text) for n in names)
    if e == "go":
        return bool(re.search(r"(?m)^package\s+\w+", text))
    if e in {"js","ts","tsx","jsx","mjs","cjs"}:
        if re.search(r"""(?:from|require\()\s*["']\.{1,2}/""", text): return True
        return any(re.search(r"""(?:from|require\()\s*["'](?:%s)(?:["'/])""" % re.escape(n), text) for n in names)
    if e in {"cs","fs"}:
        return any(re.search(r"\busing\s+%s\b" % re.escape(n), text) for n in names)
    if e in {"lisp","el","clj"}:
        return bool(re.search(r"\(in-package|\(defpackage|load-system|quickload|\brequire\b", text))
    if e == "zig":
        return bool(re.search(r"@import\(\"([^\"]*src|[^\"]*cwd|[^\"]*root)", text))
    return False

SAFE_CALLS = {"new","from","default","parse","format","vec","Some","Ok","Err","None","String","Vec",
              "range","len","str","int","float","list","dict","set","tuple","bool","isinstance","issubclass",
              "abs","min","max","sum","any","all","sorted","reversed","enumerate","zip","map","filter","round",
              "ord","chr","hex","bin","repr","slice","pow","divmod","super",
              "test","it","describe","beforeEach","afterEach","before","after","expect","assert","assert_eq",
              "assert_ne","debug_assert","debug_assert_eq","debug_assert_ne","assert_matches","assert_equal",
              "assert_raises","deftest","raises","parametrize","skip","xfail",
              "for","if","while","match","loop","return","catch","with","switch","else","case","try","except","finally",
              "in","is","not","and","or","del","lambda","yield","await","raise","pass","global","nonlocal","let",
              "from_str","to_bytestring","try_from","try_into","id","from_utf8","to_str","as_bytes","sizeof"}

CALL_RE = re.compile(r"([A-Za-z_]\w*(?:\s*(?:::|\.)\s*[A-Za-z_]\w*)*)\s*\(")
FUNC_RE = re.compile(r"\b(?:pub\s+)?(?:async\s+)?(?:fn|def|func|function)\s+([A-Za-z_]\w*)|(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_]\w*\s*=>)")

STD_TYPES = {"String","Vec","HashMap","BTreeMap","HashSet","BTreeSet","Box","Arc","Rc","Cell","RefCell",
             "Regex","Json","Value","Map","Seq","Number","Cow","Bytes","Chars","Iter","Option","Result","Range","VecDeque"}
STD_HEADS = STD_TYPES | {"Ordering","From","Into","TryFrom","TryInto","AsRef","AsMut","Default","Clone","Copy",
             "Debug","Display","Iterator","IntoIterator","ToString","FromStr",
             "f32","f64","i8","i16","i32","i64","i128","u8","u16","u32","u64","u128","usize","isize","str","char","bool"}
RS_STD_MODULES = set("""
    core alloc fmt mem slice iter vec option result cmp hash borrow convert marker ops ptr rc arc ascii num str string hint any cell refcell
""".split())
PY_STD_MODULES = set("""
    json math re collections itertools functools dataclasses typing enum operator statistics decimal fractions textwrap struct binascii zlib csv fnmatch heapq bisect array numbers difflib hashlib hmac calendar uuid types contextlib typing_extensions
""".split())
JS_STD_MODULES = set("""
    Math JSON Object Array Number String Boolean RegExp Map Set Reflect Intl
""".split())
AMBIG = object()
STR_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')

COMMENT_RE = re.compile(r"(?s)/\*.*?\*/|(?://|#(?![\[!]))[^\n]*")
DEF_HEAD_RE = re.compile(r"(?:\b(?:class|def|struct|enum|trait|impl|interface|protocol|extension|namespace|object|type|fn|func|function|mod|const|static|let|var|record|union))\s+$")

def calls_in(text):
    masked = STR_RE.sub('""', text)
    masked = COMMENT_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), masked)
    out = []
    for m in CALL_RE.finditer(masked):
        before = masked[m.start()-1] if m.start() else ""
        if before in {"!", "[", "#", "@"}: continue
        expr = m.group(1)
        if expr.strip() == "pub": continue
        if DEF_HEAD_RE.search(masked[max(0, m.start()-24):m.start()]): continue
        parts = [p.strip() for p in re.split(r"::|\.", expr)]
        chained = before == "."
        dotted = "." in expr
        out.append((parts[-1], parts, dotted, chained))
    return out

def function_map(repo, overlay=None, exact=False):
    fmap = {"root": repo, "defs": {}, "files": set(), "mods": {}, "modules": None, "overlay": overlay or {}, "exact": exact}
    exts = {"rs","py","zig","go","js","ts","tsx","jsx","mjs","cjs","cs","lisp","el","rb","lua"}
    rels = list(overlay.keys()) if exact and overlay is not None else tracked(repo)
    for rel in rels:
        if ext_of(rel) not in exts or any(x in SKIP_DIRS for x in rel.split("/")): continue
        if overlay and rel in overlay:
            text = overlay[rel]
        else:
            try: text = open(os.path.join(repo, rel), encoding="utf-8", errors="ignore").read()
            except OSError: continue
        fmap["files"].add(rel)
        marks = [(m.start(), m.group(1) or m.group(2)) for m in FUNC_RE.finditer(text)]
        for i, (start, name) in enumerate(marks):
            stop = marks[i+1][0] if i + 1 < len(marks) else len(text)
            fmap["defs"].setdefault(name, []).append({"rel": rel, "start": start, "body": text[start:stop]})
    return fmap

def module_of(rel):
    parts = rel.split("/")
    stem = parts[-1].rsplit(".",1)[0]
    if stem in {"mod","index","__init__","main","lib"} and len(parts) > 1: return parts[-2]
    return stem

def imported_modules(rel, text):
    mods = set()
    for m in re.finditer(r"(?m)^\s*from\s+([\w.]+)\s+import|^\s*import\s+([\w.]+)", text):
        mod = m.group(1) or m.group(2)
        mods.add(mod.split(".")[0]); mods.add(mod.split(".")[-1])
    e = ext_of(rel)
    if e == "rs":
        for m in re.finditer(r"\buse\s+([A-Za-z_]\w*(?:::\w+)*)", text):
            path = m.group(1)
            if path.split("::")[0] not in {"std","core","alloc"}:
                mods.update({path.split("::")[0], path.split("::")[-1]})
    if e in {"js","ts","tsx","jsx","mjs","cjs"}:
        for m in re.finditer(r"""(?:from|require\()\s*["']([^"']+)["']""", text):
            mods.add(os.path.basename(m.group(1)).rsplit(".",1)[0])
    if e == "go":
        for m in re.finditer(r'"([\w./-]+)"', text):
            mods.add(m.group(1).rsplit("/",1)[-1])
    return {m for m in mods if m}

def repo_modules(fmap):
    mods = fmap.get("modules")
    if mods is None:
        mods = {module_of(rel) for rel in (fmap.get("files") or {})}
        fmap["modules"] = mods
    return mods

def file_mods(fmap, rel):
    cache = fmap.setdefault("mods", {})
    if rel not in cache:
        overlay = fmap.get("overlay") or {}
        if rel in overlay:
            text = overlay[rel]
        elif fmap.get("exact"):
            text = ""
        else:
            text = ""
            try: text = open(os.path.join(fmap.get("root") or ".", rel), encoding="utf-8", errors="ignore").read()
            except OSError: pass
        cache[rel] = imported_modules(rel, text)
    return cache[rel]

def resolve_call(name, rel, fmap, qual=""):
    lang = EXT_LANG.get(ext_of(rel), ext_of(rel))
    defs = [d for d in ((fmap.get("defs") or {}).get(name) or ())
            if EXT_LANG.get(ext_of(d["rel"]), ext_of(d["rel"])) == lang]
    if qual and qual not in {"crate", "super", "self", "Self"}:
        defs = [d for d in defs if module_of(d["rel"]) == qual]
    if not defs: return None
    pool = ([d for d in defs if d["rel"] == rel]
            or [d for d in defs if module_of(d["rel"]) in file_mods(fmap, rel)]
            or defs)
    return pool[0] if len(pool) == 1 else AMBIG

def follows_clean(d, fmap, stack, depth):
    key = (d["rel"], d["start"])
    if key in stack: return True
    stack.add(key)
    try: return traced_unit(d["rel"], d["body"], fmap, stack, depth + 1)
    finally: stack.discard(key)

def std_receiver_ok(rel, path, name, dotted, fmap):
    lang = EXT_LANG.get(ext_of(rel), ext_of(rel))
    qual = path[-2] if len(path) > 1 else ""
    if lang == "rs":
        if not dotted and (qual in RS_STD_MODULES or qual in STD_HEADS):
            return True
        return False
    if lang == "py":
        if qual in PY_STD_MODULES and qual in file_mods(fmap, rel):
            return not (qual == "json" and name in {"load", "dump"})
        return False
    if lang == "js":
        return qual in JS_STD_MODULES
    return False

def traced_unit(rel, text, fmap, stack, depth=0):
    if spawn_hit(rel, text): return False
    if depth > 32: return False
    for name, path, dotted, chained in calls_in(text):
        qual = path[-2] if len(path) > 1 else ""
        if chained:
            return False
        if qual == "":
            d = resolve_call(name, rel, fmap, qual)
            if d is AMBIG: return False
            if d is None:
                if name in SAFE_CALLS or name in STD_HEADS or name.startswith("assert"): continue
                return False
            if not follows_clean(d, fmap, stack, depth): return False
            continue
        if qual in {"crate", "super", "self", "Self"} or qual in repo_modules(fmap):
            d = resolve_call(name, rel, fmap, qual)
            if d is None or d is AMBIG: return False
            if not follows_clean(d, fmap, stack, depth): return False
            continue
        if std_receiver_ok(rel, path, name, dotted, fmap):
            continue
        return False
    return True

def unit_proven(rel, text, fmap):
    return traced_unit(rel, text, fmap, set())

def classify_test(rel, text, names, fmap):
    named = e2e_named(rel)
    if named: return "e2e", named
    hit = spawn_hit(rel, text)
    if hit: return "e2e", hit
    if not internal_ref(rel, text, names): return "unknown", ""
    if not unit_proven(rel, text, fmap): return "unknown", ""
    return "unit", ""

def test_root(rel):
    parts = rel.split("/")
    for k, seg in enumerate(parts[:-1]):
        if seg.lower() in TEST_DIR_NAMES or TEST_PROJ_RE.search(seg):
            return "/".join(parts[:k+1])
    return ""

def drop_spans(src, spans):
    lines = src.split("\n")
    drop = set()
    for a, b in spans: drop.update(range(max(a, 0), b + 1))
    out, after = [], False
    for i, l in enumerate(lines):
        if i in drop:
            after = True; continue
        if after and l.strip() == "" and out and out[-1].strip() == "":
            after = False; continue
        if l.strip(): after = False
        out.append(l)
    while out and out[-1].strip() == "": out.pop()
    body = "\n".join(out)
    return body + "\n" if body else body

def rust_str_end(text, i):
    j = i - 1; hashes = 0
    while j >= 0 and text[j] == "#": hashes += 1; j -= 1
    if j >= 0 and text[j] == "r":
        close = '"' + "#" * hashes
        k = text.find(close, i + 1)
        return len(text) if k < 0 else k + len(close)
    k = i + 1
    while k < len(text):
        if text[k] == "\\": k += 2; continue
        if text[k] == '"': return k + 1
        k += 1
    return len(text)

def rust_char_end(text, j, n):
    if j + 1 < n and text[j + 1] == "\\":
        k = text.find("'", j + 2, min(n, j + 16))
        if k >= 0 and "\n" not in text[j:k]:
            return k + 1
    if j + 2 < n and text[j + 2] == "'" and text[j + 1] not in {"\n", "'"}:
        return j + 3
    return None

def rust_block_comment_end(text, j, n):
    depth = 1; j += 2
    while j < n and depth > 0:
        if text.startswith("/*", j): depth += 1; j += 2
        elif text.startswith("*/", j): depth -= 1; j += 2
        else: j += 1
    return j

def rust_brace_end(text, i):
    n = len(text); depth = 0; j = i
    while j < n:
        c = text[j]
        if c == '"': j = rust_str_end(text, j); continue
        if c == "'":
            ce = rust_char_end(text, j, n)
            if ce is not None: j = ce; continue
        if text.startswith("//", j):
            k = text.find("\n", j); j = n if k < 0 else k; continue
        if text.startswith("/*", j):
            j = rust_block_comment_end(text, j, n); continue
        if c == "{": depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0: return j + 1
        j += 1
    return n

def rust_item_end(text, i):
    n = len(text); j = i
    while j < n:
        c = text[j]
        if c == '"': j = rust_str_end(text, j); continue
        if c == "'":
            ce = rust_char_end(text, j, n)
            if ce is not None: j = ce; continue
        if text.startswith("//", j):
            k = text.find("\n", j); j = n if k < 0 else k; continue
        if text.startswith("/*", j):
            j = rust_block_comment_end(text, j, n); continue
        if c == "{": return rust_brace_end(text, j)
        if c == ";": return j + 1
        j += 1
    return n

RUST_ATTR_RE = re.compile(r"^\s*#\[.*\]\s*$")
RUST_CFG_TEST_RE = re.compile(r"^\s*#\[\s*cfg\(\s*(?:all\s*\(\s*)?test\b[^\]]*\]\s*$")
RUST_TEST_ATTR_RE = re.compile(r"^\s*#\[\s*(?:[A-Za-z_][\w:]*::)?test\s*(?:\(.*\))?\s*\]\s*$")

def rust_test_spans(text):
    lines = text.split("\n")
    starts, off = [], 0
    for l in lines: starts.append(off); off += len(l) + 1
    spans, i = [], 0
    while i < len(lines):
        if not (RUST_CFG_TEST_RE.match(lines[i]) or RUST_TEST_ATTR_RE.match(lines[i])):
            i += 1; continue
        a = i
        while a > 0 and RUST_ATTR_RE.match(lines[a-1]): a -= 1
        k = i + 1
        while k < len(lines) and RUST_ATTR_RE.match(lines[k]): k += 1
        while k < len(lines) and lines[k].strip() == "": k += 1
        if k >= len(lines): break
        end = rust_item_end(text, starts[k])
        last = text.count("\n", 0, end)
        spans.append({"start": a, "end": last, "text": "\n".join(lines[a:last+1])})
        i = last + 1
    return spans

def py_test_spans(text):
    try: tree = ast.parse(text)
    except (SyntaxError, ValueError): return []
    lines = text.split("\n")
    spans = []
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not re.match(r"^test_?", n.name): continue
        elif isinstance(n, ast.ClassDef):
            if not re.match(r"^(?:Test[A-Z0-9_]|TestCase)", n.name): continue
        else:
            continue
        first = min([d.lineno for d in getattr(n, "decorator_list", [])] + [n.lineno])
        last = (getattr(n, "end_lineno", None) or n.lineno) - 1
        spans.append({"start": first - 1, "end": last, "text": "\n".join(lines[first-1:last+1])})
    return spans

ZIG_TEST_RE = re.compile(r"^[ \t]*test\b[^{;]*\{")

def zig_test_spans(text):
    lines = text.split("\n")
    starts, off = [], 0
    for l in lines: starts.append(off); off += len(l) + 1
    spans = []
    for i, l in enumerate(lines):
        m = ZIG_TEST_RE.match(l)
        if not m: continue
        brace = starts[i] + m.end() - 1
        end = rust_brace_end(text, brace)
        last = text.count("\n", 0, end)
        spans.append({"start": i, "end": last, "text": "\n".join(lines[i:last+1])})
    return spans

def test_spans(rel, text):
    e = ext_of(rel)
    if e == "rs": return rust_test_spans(text)
    if e == "py": return py_test_spans(text)
    if e == "zig": return zig_test_spans(text)
    return []

def strip_test_blocks(rel, src, fmap):
    drop = [(s["start"], s["end"]) for s in test_spans(rel, src) if unit_proven(rel, s["text"], fmap)]
    return drop_spans(src, drop) if drop else src

def cargo_trim(text, doomed=()):
    lines = text.split("\n")
    out, i, changed = [], 0, False
    while i < len(lines):
        h = re.match(r"^\s*\[\[?([^\]]+)\]\]?\s*(?:#.*)?$", lines[i])
        name = h.group(1).strip() if h else ""
        end = i
        if h:
            end = i + 1
            while end < len(lines) and not re.match(r"^\s*\[", lines[end]): end += 1
        drop = False
        if name == "test":
            block = "\n".join(lines[i:end])
            pm = re.search(r"^\s*path\s*=\s*\"([^\"]+)\"", block, re.M)
            nm = re.search(r"^\s*name\s*=\s*\"([^\"]+)\"", block, re.M)
            target = os.path.normpath(pm.group(1)).replace(os.sep, "/") if pm else ""
            drop = bool(target and target in doomed) or bool(nm and not target and nm.group(1) in {r.rsplit("/",1)[-1].rsplit(".",1)[0] for r in doomed})
        if drop:
            changed = True; i = end
            continue
        out.append(lines[i]); i += 1
    while out and out[-1].strip() == "": out.pop()
    return "\n".join(out) + "\n", changed

def plan_tests(repo, exclude, only=None, fmap=None):
    files = [f for f in tracked(repo) if not any(x in SKIP_DIRS for x in f.split("/")) and os.path.isfile(os.path.join(repo, f))]
    if only:
        scoped = {os.path.relpath(os.path.abspath(x), repo).replace(os.sep, "/") for x in only}
        files = [f for f in files if f in scoped]
    if not files: return [], [], {}
    names = project_names(repo)
    fmap = function_map(repo) if fmap is None else fmap
    cands, keeps = [], []
    for rel in files:
        if ignored(exclude, rel) or not test_candidate(rel): continue
        full = os.path.join(repo, rel)
        if ext_of(rel) in DATA_EXTS:
            cands.append(rel); continue
        try: text = open(full, encoding="utf-8", errors="ignore").read()
        except OSError:
            keeps.append((full, "keep-e2e:unreadable test file", 0)); continue
        verdict, why = classify_test(rel, text, names, fmap)
        if verdict == "e2e": keeps.append((full, "keep-e2e:" + why, 0))
        elif verdict == "unknown": keeps.append((full, "keep-unknown:no evidence it is a unit test", 0))
        else: cands.append(rel)
    roots = {test_root(os.path.relpath(p, repo).replace(os.sep, "/")) for p, kind, _ in keeps if kind.startswith("keep-e2e")}
    pending = []
    for rel in cands:
        if test_root(rel) in roots and any(s.lower() in FIXTURE_DIR_NAMES for s in rel.split("/")[:-1]):
            keeps.append((os.path.join(repo, rel), "keep-e2e:fixtures of end-to-end tests", 0)); continue
        pending.append(rel)
    cands = pending
    cargo = {}
    for rel in files:
        if rel.rsplit("/",1)[-1] == "Cargo.toml":
            try: cargo[rel] = open(os.path.join(repo, rel), encoding="utf-8", errors="ignore").read()
            except OSError: pass
    declared = set()
    for rel, text in cargo.items():
        sec = ""
        for line in text.split("\n"):
            h = re.match(r"^\s*\[\[?([^\]]+)\]\]?\s*$", line)
            if h: sec = h.group(1).strip(); continue
            m = re.match(r"^\s*path\s*=\s*\"([^\"]+)\"", line)
            if m and sec != "test" and not sec.startswith("dev-dependencies"):
                declared.add(os.path.normpath(os.path.join(rel.rsplit("/",1)[0], m.group(1))).replace(os.sep, "/"))
    remaining = [f for f in files if f not in set(cands) and f.rsplit("/",1)[-1] != "Cargo.toml"]
    blob = corpus(repo, remaining)
    deletes = []
    for rel in cands:
        base = rel.rsplit("/",1)[-1]
        stem = stem_of(rel)
        needles = [base] + ([stem] if len(stem) >= 8 and base not in COMMON_BASENAMES else [])
        if rel in declared:
            keeps.append((os.path.join(repo, rel), "keep-ref:declared as a Cargo target", 0)); continue
        if rel.encode() in blob or any(n not in COMMON_BASENAMES and n.encode() in blob for n in needles):
            keeps.append((os.path.join(repo, rel), "keep-ref:referenced by retained files", 0)); continue
        deletes.append(rel)
    edits = {}
    for rel, text in cargo.items():
        new, changed = cargo_trim(text, doomed=set(deletes))
        if changed and new != text: edits[os.path.join(repo, rel)] = new
    return deletes, keeps, edits

def write_text(path, text):
    try:
        mode = os.stat(path).st_mode
        if not os.access(path, os.W_OK): os.chmod(path, mode | 0o200)
        open(path, "w", encoding="utf-8", newline="").write(text)
        os.chmod(path, mode)
    except OSError:
        return False
    return True

def apply(repo, dry=False, fmt=False, force=False, only=None, strip_tests=False):
    changes = []
    if not force:
        reason = policy_reason(repo)
        if reason.startswith("explicit off"):
            return [("", "skip-explicit-off", 0)]
        if not reason:
            return [("", "skip-not-enrolled", 0)]
    exclude = ignore_patterns(repo)
    tests = tests_on(repo, strip_tests)
    fmap = function_map(repo) if tests else {}
    deletes, keeps, edits = plan_tests(repo, exclude, only, fmap) if tests else ([], [], {})
    doomed = {os.path.join(repo, rel) for rel in deletes}
    hold = {p for p, kind, _ in keeps if kind.startswith(("keep-e2e", "keep-unknown", "keep-ref:"))}
    lf = lang_files(repo, exclude)
    only_abs = {os.path.abspath(x) for x in only} if only else set()
    if only:
        lf = {k: [f for f in v if f in only_abs] for k, v in lf.items()}
        lf = {k: v for k, v in lf.items() if v}
    nodes_by_file, errs_before, containers = scan_all(lf)
    edited_by_lang, orig, counts = {}, {}, {}
    for lang, files in lf.items():
        byfile = {f: nodes_by_file[f] for f in files if nodes_by_file.get(f)}
        targets = [f for f in files if byfile.get(f) or tests]
        for f in targets:
            if f in doomed or not os.path.isfile(f): continue
            try:
                text = open(f, encoding="utf-8", newline="").read()
            except UnicodeDecodeError:
                changes.append((f, "skip-encoding", 0)); continue
            ns = byfile.get(f, [])
            new = strip_src(text, ns, containers.get(f, ()))
            if tests and f not in hold:
                new = strip_test_blocks(os.path.relpath(f, repo).replace(os.sep, "/"), new, fmap)
            if new != text:
                edited_by_lang.setdefault(lang, {})[f] = new
                orig[f] = text
                counts[f] = len(ns)
    if dry:
        for files in edited_by_lang.values():
            for f in files: changes.append((f, "strip", counts[f]))
    elif edited_by_lang:
        bad_io = set()
        for files in edited_by_lang.values():
            for f, new in list(files.items()):
                if not write_text(f, new):
                    bad_io.add(f); changes.append((f, "REJECT_IO", 0))
        for lang in list(edited_by_lang):
            edited_by_lang[lang] = {f: v for f, v in edited_by_lang[lang].items()
                                    if f not in bad_io and os.path.exists(f)}
            if not edited_by_lang[lang]: del edited_by_lang[lang]
        errs_after = {}
        if edited_by_lang:
            _, errs_after, _ = scan_all({lang: list(files) for lang, files in edited_by_lang.items()})
        for lang in list(edited_by_lang):
            for f in list(edited_by_lang[lang]):
                if errs_before.get(f, 0) == 0 and errs_after.get(f, 0) > 0:
                    write_text(f, orig[f])
                    changes.append((f, "REJECT_SYNTAX", counts[f]))
                    del edited_by_lang[lang][f]
            if not edited_by_lang[lang]: del edited_by_lang[lang]
        for lang, files in edited_by_lang.items():
            for f in files:
                changes.append((f, "strip", counts[f]))
                if fmt:
                    c = fmt_cmd(repo, lang, f)
                    if c: sh(c)
    md_texts = None
    for m in tracked(repo):
        if only and os.path.join(repo, m) not in only_abs: continue
        if not m.lower().endswith((".md",".mdx")): continue
        if any(x in SKIP_DIRS for x in m.split("/")): continue
        pol = md_policy(m)
        if pol == "legal":
            changes.append((os.path.join(repo,m), "keep-legal", 0)); continue
        if pol != "drop": continue
        if ignored(exclude, m): continue
        if md_texts is None: md_texts = ref_texts(repo)
        refs = refs_to(repo, m, md_texts)
        if refs and not force:
            changes.append((os.path.join(repo,m), "keep-referenced", len(refs))); continue
        full = os.path.join(repo, m)
        if not os.path.exists(full):
            changes.append((full, "md-gone", 0)); continue
        changes.append((full, "rm-md", 0))
        if not dry: os.remove(full)
    if tests:
        for path, why, _ in keeps: changes.append((path, why, 0))
        for rel in deletes:
            full = os.path.join(repo, rel)
            if not os.path.exists(full):
                changes.append((full, "rm-test-gone", 0)); continue
            changes.append((full, "rm-test", 0))
            if not dry: os.remove(full)
        for full, text in edits.items():
            changes.append((full, "test-wiring", 0))
            if not dry:
                if not write_text(full, text): changes.append((full, "REJECT_IO", 0))
    return changes

def default_scope(root):
    out = []
    for r in discover(root):
        if not r["owned"] or r["owner"] == "Inscendai": continue
        rel = os.path.relpath(r["path"], os.path.expanduser("~/dev"))
        if rel.startswith(("contributing/","sandbox/")): continue
        if any(x in rel for x in (".spike-work","inscend-followup","grok-presets-scratch")): continue
        out.append(r)
    return out

def staged(repo):
    return [f for f in git(repo,"diff","--cached","--name-only","--diff-filter=ACMR","-z").stdout.split("\0") if f]

def diff_added_lines(out):
    lines = set()
    for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", out, re.M):
        start = int(m.group(1)); count = int(m.group(2) or 1)
        lines.update(range(start, start + count))
    return lines

def unquote_git_path(s):
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        s = s[1:-1]; out = bytearray(); i = 0
        while i < len(s):
            if s[i] == "\\" and i + 1 < len(s):
                c = s[i+1]
                mapping = {"a":7,"b":8,"f":12,"n":10,"r":13,"t":9,"v":11,"\\":92,'"':34}
                if c in mapping: out.append(mapping[c]); i += 2; continue
                if c in "01234567":
                    k = i + 1
                    while k < len(s) and k < i + 4 and s[k] in "01234567": k += 1
                    out.append(int(s[i+1:k], 8)); i = k; continue
                out.extend(c.encode()); i += 2; continue
            out.extend(s[i].encode()); i += 1
        return out.decode("utf-8", "replace")
    return s

def batch_diff_added(repo, args, paths):
    out = collections.defaultdict(set)
    paths = [p for p in dict.fromkeys(paths) if p]
    if not paths: return out
    for i in range(0, len(paths), 256):
        part = paths[i:i+256]
        p = sh(["git","-C",repo,"-c","core.quotepath=false","diff",*args,"-U0","-M","--no-color","--no-ext-diff","--",*part])
        cur = None
        for line in p.stdout.splitlines():
            if line.startswith("diff --git "):
                cur = None
            elif line.startswith("+++ "):
                raw = line[4:].rstrip("\t")
                if raw == "/dev/null":
                    cur = None
                else:
                    raw = unquote_git_path(raw)
                    if raw.startswith(("a/","b/")): raw = raw[2:]
                    cur = raw
                    out.setdefault(cur, set())
            elif line.startswith("@@ ") and cur is not None:
                out[cur].update(diff_added_lines(line))
    return out

def ignored(patterns, path):
    return any(fnmatch.fnmatch(path, pat) or path.startswith(pat.rstrip("/") + "/") for pat in patterns)

SWEEP_KEY = "cleanker.policy"

def parse_config(out):
    d = {}
    for rec in out.split("\0"):
        if not rec: continue
        k, sep, v = rec.partition("\n")
        d[k.lower()] = v if sep else ""
    return d

@functools.lru_cache(maxsize=512)
def git_config(repo):
    local = parse_config(git(repo,"config","--local","--list","-z").stdout)
    merged = parse_config(git(repo,"config","--list","-z").stdout)
    return local, merged

def setting(repo, key):
    local, merged = git_config(repo)
    k = key.lower()
    if k in local: return local[k].strip()
    return merged.get(k,"").strip()

def remote_owner(repo):
    rem = remotes(repo).get("origin","")
    m = re.search(r"[:/]([^/:]+)/[^/]+?(?:\.git)?$", rem)
    return m.group(1) if m else ""

def shadowed(repo):
    return git_config(repo)[0].get("core.hookspath","").strip()

def truthy(v):
    return v.strip().lower() in {"true","1","yes","on"}

def policy_reason(repo):
    local, merged = git_config(repo)
    if SWEEP_KEY in local:
        return "explicit on" if truthy(local[SWEEP_KEY]) else "explicit off"
    if truthy(local.get("cleanker.sweep","")):
        return "explicit sweep on"
    top = git(repo,"rev-parse","--show-toplevel").stdout.strip() or os.path.abspath(repo)
    top = os.path.realpath(top)
    dev = os.path.realpath(os.path.expanduser("~/dev"))
    for sub in ("contributing","ref","archive"):
        root = os.path.join(dev, sub)
        if top == root or top.startswith(root + os.sep):
            return ""
    if "upstream" in remotes(repo):
        return ""
    roots = git(repo,"log","--max-parents=0","--format=%an%x00%ae","HEAD")
    if roots.returncode == 0 and roots.stdout.strip():
        for rec in roots.stdout.strip().splitlines():
            if "y0usaf" not in rec.lower():
                return ""
    owners = setting(repo,"cleanker.owners").replace(",", " ").split()
    if owners:
        owner = remote_owner(repo)
        if owner and owner in owners: return "owner " + owner
        if not owner:
            roots_cfg = setting(repo,"cleanker.roots").replace(",", " ").split()
            for root in roots_cfg:
                root = os.path.expanduser(root)
                if top == root or top.startswith(root.rstrip("/") + "/"): return "path " + root
    if truthy(merged.get(SWEEP_KEY,"")):
        return "explicit on"
    return ""

def enrolled(repo):
    reason = policy_reason(repo)
    return bool(reason) and not reason.startswith("explicit off")

def enroll(paths, on):
    done = []
    for p in paths:
        if on: git(p,"config","--local",SWEEP_KEY,"true")
        else: git(p,"config","--local","--unset",SWEEP_KEY)
        git_config.cache_clear()
        done.append((p, enrolled(p)))
    return done

def ignore_patterns(top, sha=None):
    if sha:
        p = git(top,"show","%s:.cleankerignore" % sha)
        raw = p.stdout if p.returncode == 0 else ""
    else:
        raw = git(top,"show",":.cleankerignore").stdout
        if not raw:
            path = os.path.join(top, ".cleankerignore")
            raw = open(path).read() if os.path.exists(path) else ""
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"): continue
        if line in {"*", "**", "/*"}: continue
        out.append(line)
    return out

def pre_push() -> int:
    top = git(os.getcwd(),"rev-parse","--show-toplevel").stdout.strip()
    if not top or not enrolled(top): return 0
    if os.environ.get("CLEANKER_SKIP") == "1": return 0
    empty = git(top,"hash-object","-t","tree","/dev/null").stdout.strip()
    by_sha = collections.defaultdict(set)
    bases = {}
    for line in sys.stdin.read().splitlines():
        parts = line.split()
        if len(parts) < 4: continue
        local_sha, remote_sha = parts[1], parts[3]
        if set(local_sha) == {"0"}: continue
        if set(remote_sha) != {"0"}:
            base_list = [remote_sha]
            out = git(top,"diff","--name-only","-z","%s..%s" % (remote_sha, local_sha)).stdout
        elif git(top,"for-each-ref","--count=1","refs/remotes").stdout.strip():
            revs = git(top,"rev-list","--boundary",local_sha,"--not","--remotes").stdout.split()
            base_list = [x[1:] for x in revs if x.startswith("-")] or [empty]
            out = git(top,"log","--format=","--name-only","-z",local_sha,"--not","--remotes").stdout
        else:
            base_list = [empty]
            out = git(top,"diff","--name-only","-z","%s..%s" % (empty, local_sha)).stdout
        bases[local_sha] = base_list
        for f in out.split("\0"):
            f = f.strip("\n")
            if f: by_sha[local_sha].add(f)
    if not by_sha: return 0
    bad = []
    tmps = []
    check_tests = tests_on(top)
    try:
        for local_sha, changed in by_sha.items():
            patterns = ignore_patterns(top, sha=local_sha)
            entries = tree_entries(top, local_sha)
            files = sorted(f for f in changed if f in entries and not ignored(patterns, f) and not any(x in SKIP_DIRS for x in f.split("/")))
            if not files: continue
            added_by_file = {}
            for base in bases[local_sha]:
                part = batch_diff_added(top, ["%s..%s" % (base, local_sha)], files)
                for path, lines in part.items():
                    added_by_file.setdefault(path, set()).update(lines)
            def added_for(path):
                return added_by_file.get(path, set())
            md = [f for f in files if f.lower().endswith((".md",".mdx")) and md_policy(f) == "drop"]
            want = {entries[f][0] for f in files if not f.lower().endswith((".md",".mdx")) and (lang_of(f) or (check_tests and (test_candidate(f) or ext_of(f) in {"rs","py","zig"})))}
            need_tree = bool(md or check_tests)
            tree_blobs = {}
            if need_tree:
                for path, (oid, size) in entries.items():
                    if size <= 2_000_000 and not any(x in SKIP_DIRS for x in path.split("/")):
                        want.add(oid)
            raw_oids = batch_objects(top, list(want))
            if need_tree:
                for path, (oid, size) in entries.items():
                    if size <= 2_000_000 and oid in raw_oids: tree_blobs[path] = raw_oids[oid]
            lf = collections.defaultdict(list)
            tmp_of = {}
            for f in files:
                low = f.lower()
                if low.endswith((".md",".mdx")): continue
                lang = lang_of(f)
                oid = entries[f][0]
                if not lang or oid not in raw_oids: continue
                ext = ext_of(low) or "txt"
                fd, tmp = tempfile.mkstemp(suffix="." + ext)
                os.close(fd)
                with open(tmp,"wb") as fh: fh.write(raw_oids[oid])
                tmps.append(tmp)
                lf[lang].append(tmp)
                tmp_of[tmp] = f
            nodes_by_file, _, _ = scan_all(lf)
            for tmp, nodes in nodes_by_file.items():
                f = tmp_of.get(tmp)
                if not f: continue
                added = added_for(f)
                if not added: continue
                data = raw_oids[entries[f][0]]
                for n in nodes:
                    if classified(n["text"]) == "keep": continue
                    line = data.count(b"\n", 0, n["range"]["byteOffset"]["start"]) + 1
                    if line not in added: continue
                    bad.append((f, n["text"].strip().splitlines()[0][:60]))
            if md:
                hay = corpus(top, list(tree_blobs.keys()), blobs=tree_blobs)
                for m in md:
                    added = added_for(m)
                    if not added: continue
                    blob = raw_oids.get(entries[m][0], b"")
                    lines = blob.decode("utf-8", "ignore").split("\n")
                    if not any(i - 1 < len(lines) and lines[i-1].strip() for i in added): continue
                    if refs_in(m, hay): continue
                    bad.append((m, "unreferenced prose"))
            if check_tests:
                names = project_names(top, commit_files=tree_blobs)
                overlay = {p: data.decode("utf-8", "ignore") for p, data in tree_blobs.items()}
                fmap = function_map(top, overlay=overlay, exact=True)
                for f in files:
                    oid = entries[f][0]
                    if oid not in raw_oids: continue
                    added = added_for(f)
                    if not added: continue
                    text = raw_oids[oid].decode("utf-8", "ignore")
                    if test_candidate(f):
                        if classify_test(f, text, names, fmap)[0] != "unit": continue
                        spans = test_spans(f, text)
                        newer = not any(f in tree_paths(top, b) for b in bases[local_sha])
                        if newer or any(any(i + 1 in added for i in range(s["start"], s["end"] + 1)) for s in spans):
                            bad.append((f, "unit test (cleanker.strip-tests)"))
                        continue
                    if ext_of(f) not in {"rs","py","zig"} or e2e_named(f): continue
                    if any(unit_proven(f, s["text"], fmap) and any(i + 1 in added for i in range(s["start"], s["end"] + 1)) for s in test_spans(f, text)):
                        bad.append((f, "in-file unit test (cleanker.strip-tests)"))
    finally:
        for tmp in tmps:
            try: os.unlink(tmp)
            except OSError: pass
    if not bad: return 0
    for path, why in bad[:40]:
        print("cleanker: %s: %s" % (path, why))
    print("cleanker: %d violation(s) in the commits being pushed; `cleanker clean` fixes them, CLEANKER_SKIP=1 or --no-verify bypasses" % len(bad))
    return 1

def hook() -> int:
    top = git(os.getcwd(),"rev-parse","--show-toplevel").stdout.strip()
    if not top: return 0
    if not enrolled(top): return 0
    gd = git(top,"rev-parse","--absolute-git-dir").stdout.strip()
    for marker in ("rebase-merge","rebase-apply","MERGE_HEAD","CHERRY_PICK_HEAD"):
        if os.path.exists(os.path.join(gd, marker)): return 0
    if os.environ.get("CLEANKER_SKIP") == "1": return 0
    if not os.environ.get("CLEANKER_IN_HOOK"):
        env = dict(os.environ, CLEANKER_IN_HOOK="1")
        for cand in (os.path.join(top, ".husky", "pre-commit"), os.path.join(gd, "hooks", "pre-commit")):
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                if subprocess.run([cand], cwd=top, env=env).returncode: return 1
    patterns = ignore_patterns(top)
    bad = []
    hay = None
    blobs, tmp_of = {}, {}
    staged_files = staged(top)
    relevant, src_files = [], []
    for f in staged_files:
        if ignored(patterns, f) or any(x in SKIP_DIRS for x in f.split("/")): continue
        relevant.append(f)
        low = f.lower()
        if low.endswith((".md",".mdx")):
            if md_policy(f) == "drop":
                if hay is None: hay = corpus(top, tracked(top))
                if refs_in(f, hay): continue
                bad.append((f, 0, "markdown: unreferenced prose; only README, AGENTS and machine-read docs survive"))
            continue
        if lang_of(f): src_files.append(f)
    raw = batch_objects(top, [":" + f for f in src_files])
    for f in src_files:
        ext = ext_of(f) or "txt"
        data = raw.get(":" + f, b"")
        fd, tmp = tempfile.mkstemp(suffix="." + ext)
        os.close(fd)
        with open(tmp,"wb") as fh: fh.write(data)
        blobs[f] = (lang_of(f), data, tmp)
        tmp_of[tmp] = f
    by_lang = collections.defaultdict(list)
    for f, (lang, data, tmp) in blobs.items(): by_lang[lang].append(tmp)
    nodes_by_file, _, _ = scan_all(by_lang)
    added_cache = batch_diff_added(top, ["--cached"], src_files) if src_files else {}
    for tmp, found in nodes_by_file.items():
        f = tmp_of.get(tmp)
        if not f: continue
        added = added_cache.get(f, set())
        for n in found:
            if classified(n["text"]) == "keep": continue
            line = blobs[f][1].count(b"\n", 0, n["range"]["byteOffset"]["start"]) + 1
            if line in added:
                bad.append((f, line, n["text"].strip().splitlines()[0][:70]))
    if tests_on(top):
        names = project_names(top)
        overlay = {f: data.decode("utf-8", "ignore") for f, (_, data, _) in blobs.items()}
        fmap = function_map(top, overlay=overlay)
        for f in relevant:
            if not test_candidate(f) or e2e_named(f): continue
            text = blobs[f][1].decode("utf-8", "ignore") if f in blobs else ""
            if not text:
                try: text = open(os.path.join(top, f), encoding="utf-8", errors="ignore").read()
                except OSError: continue
            if classify_test(f, text, names, fmap)[0] == "unit":
                bad.append((f, 0, "test: unit test (cleanker.strip-tests)"))
        for f, (lang, data, tmp) in blobs.items():
            if e2e_named(f) or test_candidate(f): continue
            text = data.decode("utf-8", "ignore")
            added = added_cache.get(f, set())
            hit = 0
            for s in test_spans(f, text):
                if not unit_proven(f, s["text"], fmap): continue
                if any(i + 1 in added for i in range(s["start"], s["end"] + 1)):
                    hit = s["start"] + 1; break
            if hit: bad.append((f, hit, "test: in-file unit test (cleanker.strip-tests)"))
    for _, _, tmp in blobs.values(): os.unlink(tmp)
    if not bad:
        return 0
    for f, line, why in bad:
        print("cleanker: %s%s: %s" % (f, ":%d" % line if line else "", why))
    print("cleanker: %d violation(s); `cleanker dry-run` previews the fix, `cleanker clean` writes it; CLEANKER_SKIP=1 or --no-verify bypasses" % len(bad))
    return 1

def paths_to_repos(args, root):
    out = []
    for raw in (args or [root]):
        if raw is None: continue
        p = os.path.abspath(os.path.expanduser(raw))
        probe = p if os.path.isdir(p) else os.path.dirname(p)
        top = git(probe,"rev-parse","--show-toplevel").stdout.strip()
        if top: out.append(top)
        elif os.path.isdir(p): out.extend(r["path"] for r in default_scope(p))
        else: print("cleanker: %s is not a repository or a directory" % raw, file=sys.stderr)
    return list(dict.fromkeys(out))

def main():
    ap = argparse.ArgumentParser(prog="cleanker", description="Remove comments and unreferenced prose.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("clean","dry-run"):
        s = sub.add_parser(name)
        s.add_argument("paths", nargs="*", default=[])
        s.add_argument("--format", action="store_true", help="run the repository formatter afterwards")
        s.add_argument("--force", action="store_true", help="touch explicitly disabled repos and referenced docs")
        s.add_argument("--check", action="store_true", help="exit 1 when anything would change")
        s.add_argument("--file", action="append", default=[], help="restrict to these paths")
        s.add_argument("--strip-tests", action="store_true", help="remove non-end-to-end tests (also cleanker.strip-tests)")
    for name in ("status","enroll","disenroll"):
        s = sub.add_parser(name)
        s.add_argument("paths", nargs="*", default=[])
    sub.add_parser("hook", help="git pre-commit entry point")
    sub.add_parser("pre-push", help="git pre-push entry point")
    a = ap.parse_args()
    root = os.path.expanduser("~/dev")
    if a.cmd in {"hook","pre-push"}:
        try:
            sys.exit(hook() if a.cmd == "hook" else pre_push())
        except Exception as exc:
            print("cleanker: policy check skipped (%s: %s); commit allowed" % (exc.__class__.__name__, exc), file=sys.stderr)
            sys.exit(0)
    scope_default = root if a.cmd in {"status","enroll","disenroll"} else "."
    repos = paths_to_repos(a.paths or [scope_default], root)
    if a.cmd in {"enroll","disenroll"}:
        for p, state in enroll(repos, a.cmd == "enroll"):
            print("%-56s %-8s %s" % (os.path.relpath(p, os.path.expanduser("~")),
                                     "on" if state else "off", policy_reason(p) or "-"))
        return
    if a.cmd == "status":
        rows = []
        for r in discover(root):
            why = policy_reason(r["path"])
            local_hook = shadowed(r["path"])
            if why and local_hook: why = "shadowed by local hooksPath=" + local_hook
            rows.append((os.path.relpath(r["path"], os.path.expanduser("~")), why))
        on = [r for r in rows if r[1] and not r[1].startswith("explicit off") and not r[1].startswith("shadowed")]
        off = [r for r in rows if r not in on]
        print("enforced: %d   unenforced: %d" % (len(on), len(off)))
        for path, why in on: print("  on   %-48s %s" % (path, why))
        for path, why in off: print("  off  %-48s %s" % (path, why or "-"))
        return
    dry = a.cmd == "dry-run"
    total = collections.Counter()
    only = a.file or None
    for path in repos:
        ch = apply(path, dry=dry, fmt=a.format, force=a.force, only=only,
                   strip_tests=getattr(a, "strip_tests", False))
        n = collections.Counter(k for _, k, _ in ch)
        if not ch: continue
        rm_tests = sum(v for k, v in n.items() if k in {"rm-test", "rm-test-gone", "test-wiring"})
        kept = sum(v for k, v in n.items() if k.startswith("keep-e2e") or k.startswith("keep-ref:"))
        print("%-52s strip=%-4d md=%-3d tests=%-3d kept=%-3d referenced=%-3d legal=%-2d reject=%d" % (
            os.path.relpath(path, os.path.expanduser("~")), n["strip"], n["rm-md"],
            rm_tests, kept, n["keep-referenced"], n["keep-legal"], n["REJECT_SYNTAX"]))
        for f, k, _ in ch:
            if k == "REJECT_SYNTAX": print("   rejected %s" % f)
            if k.startswith(("keep-e2e", "keep-ref:")):
                print("   kept %s (%s)" % (os.path.relpath(f, path), k.split(":",1)[-1]))
            if k in {"skip-not-enrolled", "skip-explicit-off"}:
                print("   skipped: %s (use --force to override)" % k.replace("skip-", ""))
        for k in n: total[k] += n[k]
    if dry: print("(dry run; nothing written)")
    print("total", dict(total))
    if getattr(a, "check", False) and any(
            k in {"strip", "rm-md"} or k.startswith("rm-test") or k == "test-wiring" for k in total):
        sys.exit(1)

if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        sys.stdout = None
        os._exit(0)
