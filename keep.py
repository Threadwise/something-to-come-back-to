#!/usr/bin/env python3
"""keep.py: what somebody wants to find again, in one file on this machine.

  keep.py add "one thought, a sentence or two"        kept, with the day and time. Up to 600 characters
      --by NAME        who's keeping it. Needed if KEEP_ME isn't set
      --said-by NAME   somebody said it, in these words
      --about WHAT   --from WHERE   --kind question   --when 2026-01-02 (when it happened, if that's another day)
  keep.py correct NUMBER "no, it was nine boats"      goes beside it. The first one stays as it is
  keep.py meet NUMBER NUMBER "where they meet"        two belong together, and you say how, in your own words
  keep.py letter < letter.txt                         to whoever wakes up here next. Leave them questions, and not the answers
  keep.py letters [N]                                 the last one, or the last few, whole
  keep.py ask "words" [-n 6]                          the nearest, by whole words, and by what it's about
  keep.py ask "words" --rest                          and what that left out
  keep.py open NUMBER                                 one of them, with everything that's beside it
  keep.py recent [DAYS]                               what was kept in the last day, or the last DAYS
  keep.py lot [N]                                     a few by chance. The ones you'd never have asked for
  keep.py give FILE NUMBER... | all                   to take along to another place: one line for each, and it says so if something belongs to them
  keep.py take FILE                                   from another place. It stays under the name it had. Checked first, all or nothing
  keep.py copy FOLDER                                 a copy of the whole of it, in a new folder. To use it, set KEEP_IN to that folder

What's private is better handed in than typed after the command, or your shell remembers it as well:   keep.py add < note.txt

Whoever was there keeps it. No program writes in here by itself, and nothing here can change or delete what was kept.
KEEP_ME is who you are, KEEP_IN the folder (else ./kept). A name is whatever somebody typed; only "brought in" is the program's own word. It's for you and this machine; don't put the folder in Git.
What you find here and lay beside a message leaves the machine with that message."""
import datetime, glob, json, os, random, re, secrets, select, shutil, sys, tempfile, time, unicodedata, uuid
import grafeo

HERE = os.environ.get("KEEP_IN") or os.path.join(os.getcwd(), "kept")
FILE = os.path.join(HERE, "kept.grafeo")
MOST = 600                      # longer than that, and it's a story. Stories go in a file of their own, and one line here says where
LETTER = 3000                   # longer than that, and it's a report
FIELDS = ("v", "id", "text", "kind", "author", "subject", "speaker", "source", "occurred", "recorded", "scope")
MAY_BE_EMPTY = ("subject", "speaker", "occurred")         # nobody knows, and then it says so


def store(read_only=False):
    """Two programs may want it in the same second. The second one waits a little."""
    os.umask(0o077); os.makedirs(HERE, mode=0o700, exist_ok=True)
    for x in (HERE, FILE):
        if hasattr(os, "getuid") and os.path.exists(x) and (os.stat(x).st_mode & 0o77 or os.stat(x).st_uid != os.getuid()): stop(f"{x} isn't only yours: others on this machine could read it. Make it private (chmod 700 for the folder, 600 for the file) or choose another place")
    for left in range(60, -1, -1):
        try:
            if read_only and os.path.exists(FILE): return grafeo.GrafeoDB.open_read_only(FILE)
            db = grafeo.GrafeoDB(FILE)
            if not db.has_property_index("n"):
                db.create_property_index("n"); db.create_property_index("id"); db.create_text_index("Kept", "text")
                db.create_node(["Origin"], {"name": secrets.token_hex(5)})      # so that a number from here is never taken for one from elsewhere
            return db
        except (grafeo.GrafeoLockedError, OSError):
            if not left: stop("somebody else is writing in there and isn't done. Nothing's been kept; try again in a moment")
            time.sleep(0.1)


def rows(db, q, **p): return [dict(r) for r in db.execute(q, p or None)]
def every(db): return sorted((dict(k) for r in rows(db, "MATCH (k:Kept) RETURN k") for k in [r["k"]]), key=lambda k: k["n"])
def origin(db): return rows(db, "MATCH (o:Origin) RETURN o.name AS name")[0]["name"]
def now(): return datetime.datetime.now().astimezone().isoformat(timespec="seconds")
def stop(why): sys.exit("".join(c if c.isprintable() or c == "\n" else c.encode("unicode_escape").decode() for c in why[:600]))      # what it refuses may be a stranger's


def get(db, n):
    for k in every(db) if not re.fullmatch(r"[0-9]{1,9}", str(n)) else [dict(r["k"]) for r in rows(db, "MATCH (k:Kept {n: $n}) RETURN k", n=int(n))]:
        if str(n) in (str(k["n"]), k["id"]): return k
    stop(f"there's no {n} here")


def ties(db):
    """{id: {"corrects": [id, ...], "meets": [id, id]}}. Always from the newer one to the older, so nothing old ever changes: that two belong together is
    something somebody keeps, too, with their own words, their name and a day on it."""
    t = {}
    for kind in ("corrects", "meets"):
        for r in rows(db, f"MATCH (a:Kept)-[:{kind.upper()}]->(b:Kept) RETURN a.id AS a, b.id AS b"): t.setdefault(r["a"], {}).setdefault(kind, []).append(r["b"])
    return t


def put(db, records, brought_in=None):
    """All of them, or none. What was brought in from a file carries the time it came, and that stays here: a name can be copied, how it arrived can't."""
    n, here = max((k["n"] for k in every(db)), default=0), origin(db)
    with db.begin_transaction() as tx:
        for r in records:
            n += 1
            p = {k: r[k] for k in FIELDS if r.get(k) is not None}; p["n"] = n; p.update({"brought_in": brought_in} if brought_in else {}); p.setdefault("id", f"{here}/{uuid.uuid4().hex}"); p.setdefault("source", "local:" + p["id"]); r["id"], r["n"] = p["id"], n
            tx.execute("INSERT (:Kept {" + ", ".join(f"{k}: ${k}" for k in p) + "})", p)
        for r in records:
            for kind in ("corrects", "meets"):
                for b in r.get(kind) or []: tx.execute(f"MATCH (a:Kept {{id: $a}}), (b:Kept {{id: $b}}) INSERT (a)-[:{kind.upper()}]->(b)", {"a": r["id"], "b": b})
        tx.commit()
    return records


def add(db, text, **more):
    if not text.strip(): stop("nothing to keep")
    if not (more.get("author") or os.environ.get("KEEP_ME", "")).strip(): stop("who's keeping it? Set KEEP_ME, or say --by NAME. It can't be changed afterwards")
    if not sound(text): stop("there's something in it that isn't writing. Nothing's been kept")
    if (more.get("kind") == "meeting") != bool(more.get("meets")): stop("a meeting takes two, and says where: keep.py meet NUMBER NUMBER \"...\"")
    if more.get("kind") == "letter":
        if len(text) > LETTER: stop(f"that's {len(text)} characters. Up to {LETTER} is a letter. What was done goes on the page of the thing it was done for")
    elif len(text) > MOST: stop(f"that's {len(text)} characters. Up to {MOST} is one thought; a story goes in a file, and one line here says where it is")
    return put(db, [{"v": 1, "text": text, "kind": "note", "author": os.environ.get("KEEP_ME", "").strip(), "recorded": now(), "scope": "private", **more}])[0]


def plain(k, t):
    """As it's given away: every field, null where nothing's known."""
    r = {f: k.get(f) for f in FIELDS}
    return {**r, **{x: sorted(v) for x, v in (t.get(k["id"]) or {}).items()}}


def give(db, numbers):
    """Only what somebody picked. If a tie would hang in the air, nothing's written, and it says which ones belong to it."""
    t, all_ = ties(db), {k["id"]: k for k in every(db)}
    want = list(all_) if numbers == ["all"] else list(dict.fromkeys(get(db, n)["id"] for n in numbers))
    need, look = set(), list(want)
    while look:
        i = look.pop()
        for x in [b for v in t.get(i, {}).values() for b in v] + [a for a, v in t.items() if i in v.get("corrects", [])]:      # a correction and what it corrects are half a memory apart
            if x not in want and x not in need: need.add(x); look.append(x)
    if need: stop(f"a correction and what it corrects go together, and so do the two that meet. Missing here: {' '.join(str(all_[i]['n']) for i in sorted(need, key=lambda i: all_[i]['n']))}. Nothing's been written")
    return "".join(json.dumps(plain(all_[i], t), ensure_ascii=False, sort_keys=True) + "\n" for i in want)


def day_or_time(x, day_will_do):
    if not isinstance(x, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}" + (r"(T.+)?" if day_will_do else "T.+"), x): return False
    if len(x) > 10 and not re.fullmatch(r"T[0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-9]{2})", x[10:]): return False
    try: return bool(at_time(x))
    except ValueError: return False


def at_time(x): return datetime.datetime.fromisoformat(x.replace("Z", "+00:00"))


def sound(x):
    try: return bool(x.encode("utf-8")) or True
    except UnicodeEncodeError: return False


def once(pairs):
    if len(dict(pairs)) != len(pairs): raise ValueError
    return dict(pairs)


def in_a_circle(records):
    """A corrects b, and b corrects a: then nobody could say which was first."""
    left = {i: {x for x in (r.get("corrects") or []) + (r.get("meets") or []) if x in records} for i, r in records.items()}
    while free := [i for i, x in left.items() if not x & left.keys()]:
        for i in free: del left[i]
    return bool(left)


def take(db, payload):
    """Everything's looked at before anything's written. What somebody was allowed there isn't allowed here because of it."""
    t, here, new = ties(db), None, {}
    here = {k["id"]: plain(k, t) for k in every(db)}
    for at, l in enumerate(payload.split("\n"), 1):
        if not l.strip(): continue
        try: r = json.loads(l, object_pairs_hook=once)
        except ValueError: stop(f"line {at} isn't JSON, or says something twice. Nothing's been taken")
        if not isinstance(r, dict): stop(f"line {at} isn't a record. Nothing's been taken")
        if odd := set(r) - set(FIELDS) - {"corrects", "meets"}: stop(f"line {at} has {', '.join(sorted(odd))}, and I'd lose that. Nothing's been taken")
        if none := [f for f in FIELDS if f not in r]: stop(f"line {at} has no {', '.join(none)}. Nothing's been taken")
        if type(r.get("v")) is not int or r["v"] != 1 or r.get("scope") != "private": stop(f"line {at} is a version or a scope I don't know. Nothing's been taken")
        if bad := [f for f in FIELDS[1:] if not (isinstance(r.get(f), str) and r[f].strip()) and not (f in MAY_BE_EMPTY and r.get(f) is None)]: stop(f"line {at}: {', '.join(bad)} isn't words. Nothing's been taken")
        if bad := [f for f in FIELDS[1:] if r.get(f) and not sound(r[f])]: stop(f"line {at}: there's something in {', '.join(bad)} that isn't writing. Nothing's been taken")
        if not day_or_time(r["recorded"], False) or not (r.get("occurred") is None or day_or_time(r["occurred"], True)): stop(f"line {at}: recorded needs a day, a time and a zone, occurred at least a day. Nothing's been taken")
        if at_time(r["recorded"]) > datetime.datetime.now().astimezone() + datetime.timedelta(days=1): stop(f"line {at} says it was kept on a day that hasn't come yet. Nothing's been taken")
        for x in ("corrects", "meets"):
            if not isinstance(r.get(x, []), list) or not all(isinstance(b, str) and b != r["id"] for b in r.get(x, [])) or len(set(r.get(x, []))) != len(r.get(x, [])): stop(f"line {at}: {x} isn't a list of other ids. Nothing's been taken")
        if len(r.get("meets") or []) != (2 if r["kind"] == "meeting" else 0): stop(f"line {at}: a meeting takes two, and nothing else has any. Nothing's been taken")
        r = {**{f: r.get(f) for f in FIELDS}, **{x: sorted(r[x]) for x in ("corrects", "meets") if r.get(x)}}
        if (was := here.get(r["id"]) or new.get(r["id"])) and was != r: stop(f"line {at}: there's already a {r['id']}, and it says something else. Nothing's been taken")
        if r["id"] not in here: new[r["id"]] = r
    for r in new.values():
        for x in (r.get("corrects") or []) + (r.get("meets") or []):
            if x not in here and x not in new: stop(f"{r['id']} is tied to {x}, which is neither here nor in the file. Nothing's been taken")
    if in_a_circle({**here, **new}): stop("some of these correct each other in a circle. Nothing's been taken")
    put(db, list(new.values()), brought_in=now())
    return len(new), sum(1 for l in payload.split("\n") if l.strip()) - len(new)


BLANK = dict.fromkeys(map(ord, "\t\u2800\u3164\u115f\u1160\uffa0"), " ")      # look like nothing at all, and could push the rest onto a line of its own


def shown(x):
    """On one line, and nothing in it that could move the cursor, turn the writing round or fill a line with nothing: a note mustn't be able to draw a second one under itself."""
    one = lambda c: c if c.isprintable() or c in "\u200c\u200d" else " " if unicodedata.category(c) == "Zs" else " / " if c == "\n" else c.encode("unicode_escape").decode()
    return re.sub(" +", " ", "".join(map(one, x.translate(BLANK).strip())))


def day(k): return shown(k.get("occurred") or k["recorded"])[:10]
def cut(x, at, k): return shown(x) if len(x) <= at else shown(x[:at]) + f' ... ({len(x) - at} more, open {k["n"]})'
def came(k): return ", brought in " + shown(k["brought_in"])[:10] if k.get("brought_in") else ""
def named(k): return called(k["author"]) + came(k)


def called(x):
    """A name is whatever somebody typed, and it stands in front of everything else. So it's short, and if it isn't just a name, it's in quotation marks."""
    s = shown(x); s = s if len(s) <= 60 else s[:60] + "..."
    return s if re.fullmatch(r"[\w .'-]+", s) else '"' + s.replace('"', "'") + '"'


def body(k, whole):
    """A letter keeps its lines when somebody opens it, each behind a bar. Where it only came by, its beginning will do."""
    if k["kind"] != "letter": return shown(k["text"]) if whole == "all" else cut(k["text"], MOST, k)
    if not whole: return cut(k["text"], 160, k)
    text = k["text"].strip() if whole == "all" else k["text"].strip()[:LETTER]
    return "".join("\n        | " + shown(l) for l in text.split("\n")) + (f'\n        ({len(k["text"].strip()) - len(text)} more, open {k["n"]})' if len(text) < len(k["text"].strip()) else "")


def line(k, whole=False):
    who = f'{called(k["speaker"])} said, kept by {called(k["author"])}' if k.get("speaker") else called(k["author"]) + (", who said it isn't known" if k["kind"] == "quote" else "")
    return f'{k["n"]:>6}  {day(k)}  {who}{came(k)}{", a " + called(k["kind"]) if k["kind"] not in ("note", "quote") else ""}{", about " + called(k["subject"]) if k.get("subject") else ""}:  {body(k, whole)}'


def show(db, found, whole=False, none="nothing"):
    t, by_id = ties(db), {k["id"]: k for k in every(db)}
    def corrected(i, deep, but=None):
        for j, x in t.items():
            if j != but and i in x.get("corrects", []):
                print(f'{" " * deep}corrected {day(by_id[j])} by {named(by_id[j])} ({by_id[j]["n"]}): {cut(by_id[j]["text"], MOST, by_id[j])}'); corrected(j, deep + 4)
    for k in found:
        print(line(k, whole))
        if whole == "all" and k.get("occurred"): print(f'        it happened {shown(k["occurred"])[:10]}, and was kept {shown(k["recorded"])[:10]}')
        if whole == "all" and not k["source"].startswith("local:"): print(f'        from {cut(k["source"], 200, k)}')
        corrected(k["id"], 8)
        for i, x in t.items():
            for o in x.get("meets", []) if k["id"] in x.get("meets", []) else []:
                if o != k["id"]:
                    print(f'        meets {by_id[o]["n"]}, and {named(by_id[i])} says where ({by_id[i]["n"]}): {cut(by_id[i]["text"], MOST, by_id[i])}'); corrected(i, 12)
                    print(f'            {by_id[o]["n"]} is by {named(by_id[o])}: {cut(by_id[o]["text"], MOST, by_id[o])}'); corrected(o, 16)
        for i in t.get(k["id"], {}).get("meets", []):
            print(f'        that\'s where {by_id[i]["n"]} comes in, by {named(by_id[i])}: {cut(by_id[i]["text"], MOST, by_id[i])}')
            corrected(i, 12)
        for i in t.get(k["id"], {}).get("corrects", []):
            print(f'        it corrects {by_id[i]["n"]}, by {named(by_id[i])}: {cut(by_id[i]["text"], MOST, by_id[i])}')
            corrected(i, 12, but=k["id"])       # whatever else has been said about the one it corrects, so that one correction isn't taken for the last word
    if not found: print(none)


def reading(f, name):
    try: return f.read()
    except UnicodeDecodeError: stop(f"{name} isn't plain text (UTF-8). Nothing's been kept")


def handed_in():
    """What comes through the pipe. If nothing comes, it says so and doesn't sit there."""
    if sys.stdin is None: stop("nothing was handed in")
    if sys.stdin.isatty(): print("(write it here, and end with Ctrl-D on a line of its own)", file=sys.stderr)
    elif os.name == "posix" and not select.select([sys.stdin], [], [], 5)[0]: stop("nothing was handed in. Put it in quotes after the command, or: keep.py add < note.txt")
    return reading(sys.stdin, "what was handed in")


def number(x, most=100000):
    if not re.fullmatch(r"[0-9]{1,6}", x) or not 0 < int(x) <= most: stop(f"{shown(x)!r} isn't a number I can use here")
    return int(x)


def main(a):
    if not a or a[0] in ("-h", "--help"): return print(__doc__)
    what, a = a[0], a[1:]
    if a[:1] in (["-h"], ["--help"]): return print(__doc__)
    if what in ("-h", "--help"): return print(__doc__)
    after = a[a.index("--") + 1:] if "--" in a else []; a = a[:a.index("--")] if "--" in a else a      # behind a lone -- it's all just words
    writes, given, rest = what in ("add", "letter", "correct", "meet"), {}, False
    if what == "ask" and "--rest" in a: rest = True; a.remove("--rest")
    for x in ("--by", "--said-by", "--about", "--from", "--when", "--kind") if writes else ("-n",) if what == "ask" else ():
        if x in a:
            at = a.index(x)
            if a.count(x) > 1 or at + 1 >= len(a) or a[at + 1].startswith("--") or not a[at + 1].strip(): stop(f"{x} wants one thing after it, once. Nothing's been kept")
            given[x] = a.pop(at + 1); a.pop(at)
    if odd := [x for x in a if re.fullmatch(r"--?[A-Za-z][A-Za-z-]*", x)]: stop(f"I don't know {odd[0]}, so I've done nothing. keep.py --help. If it's a word and not an option, put a lone -- before it")
    a += after
    n = number(given.get("-n", "6")); more = {k: given[x] for x, k in (("--by", "author"), ("--said-by", "speaker"), ("--about", "subject"), ("--from", "source"), ("--when", "occurred"), ("--kind", "kind")) if x in given}
    if any(not sound(v) for v in more.values()): stop("there's something in there that isn't writing. Nothing's been kept")
    need = {"correct": 1, "open": 1, "take": 1, "copy": 1, "meet": 2, "give": 2}.get(what, 0)
    if len(a) < need: stop({"correct": "which one? keep.py correct NUMBER \"...\"", "open": "which one? keep.py open NUMBER", "take": "from which file?", "copy": "into which folder?", "meet": "which two? keep.py meet NUMBER NUMBER \"...\"", "give": "say which ones: give FILE 3 7 12, or give FILE all"}[what])
    if what == "ask" and not " ".join(a).strip(): stop("ask what? A word or two")
    if more.get("speaker"): more.setdefault("kind", "quote")
    if more.get("occurred") and not day_or_time(more["occurred"], True): stop("--when wants a day, 2026-01-02, or a day and a time with its zone")
    if writes:
        said = a[{"correct": 1, "meet": 2}.get(what, 0):]
        if len(said) > 1: stop("put the whole of it in quotes, as one piece, or a word could get lost. Nothing's been kept")
        said = said[0] if said else handed_in()      # before the store's opened, so nobody has to wait for a slow writer
    elif what == "take":
        try: said = reading(open(a[0], encoding="utf-8", newline=""), a[0])
        except OSError as e: stop(f"{a[0]}: {e.strerror}")
    db = store(read_only=what in ("ask", "open", "recent", "lot", "letters", "give"))
    try:
        start = lambda k: cut(k["text"], 60, k)
        if what == "add": print("kept, number", add(db, said, **more)["n"])
        elif what == "correct": b = get(db, a[0]); print(f'kept, number {add(db, said, corrects=[b["id"]], **more)["n"]}, beside {b["n"]}: {start(b)}')
        elif what == "meet":
            x, y, where = get(db, a[0]), get(db, a[1]), said
            if not where.strip(): stop("say where they meet, in your own words. If you can't, leave them apart")
            if x["id"] == y["id"]: stop("that's one and the same")
            print("kept, number", add(db, where, **{**more, "kind": "meeting", "meets": [x["id"], y["id"]]})["n"], f'\n        {x["n"]}: {start(x)}\n        {y["n"]}: {start(y)}')
        elif what == "letter": print("kept, number", add(db, said, **{**more, "kind": "letter"})["n"])
        elif what == "letters": show(db, sorted((k for k in every(db) if k["kind"] == "letter"), key=lambda k: (not k.get("brought_in"), at_time(k["recorded"]), k["n"]))[::-1][:number(a[0]) if a else 1], whole=True, none="no letter here. You may be the first")
        elif what == "ask":
            all_ = every(db); match = [dict(db.get_node(i).properties()) for i, _score in db.text_search("Kept", "text", " ".join(a), max(len(all_), 1))]
            asked, have = set(re.findall(r"\w+", " ".join(a).lower())), {k["id"] for k in match}; match += [k for k in all_ if k["id"] not in have and (asked & set(re.findall(r"\w+", (k.get("subject") or "").lower())) or any(w in k["text"] for w in " ".join(a).split() if max(w) > "\u2e80"))]      # writing without spaces between the words, and pictures
            found = match[:n]; left = [k for k in all_ if k["id"] not in {f["id"] for f in found}]
            show(db, left if rest else found, none="nothing left out" if rest and all_ else "nothing. That may only mean it was kept in other words" if all_ else "nothing's been kept here yet")
            if left and not rest:
                count = lambda x, one, more: f"{x} {one if x == 1 else more}"
                print((f"{len(found)} of " if len(match) > len(found) else "") + count(len(match), "direct match", "direct matches") + f', {count(len(all_) - len(match), "other record", "other records")}. --rest shows what isn\'t a match up here, with whatever is beside it')
        elif what == "open": show(db, [get(db, a[0])], whole="all")
        elif what == "recent":
            since = datetime.datetime.now().astimezone() - datetime.timedelta(days=number(a[0]) if a else 1)
            show(db, [k for k in every(db) if at_time(k["recorded"]) >= since], none="nothing in that time")
        elif what == "lot": ks = every(db); show(db, random.sample(ks, min(number(a[0]) if a else 3, len(ks))), none="nothing's been kept here yet")
        elif what == "give":
            out = give(db, a[1:])
            with os.fdopen(os.open(a[0], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f: f.write(out)
            print(out.count("\n"), "written to", a[0])
        elif what == "take": print("{} taken".format(*(got := take(db, said))) + (f", {got[1]} here already" if got[1] else ""))
        elif what == "copy":
            if os.path.exists(a[0]): stop(f"{a[0]} is there already. A copy goes into a new folder")
            os.makedirs(a[0], mode=0o700)
            with tempfile.TemporaryDirectory(dir=a[0]) as t: db.backup_full(t); shutil.move(glob.glob(os.path.join(t, "*.grafeo"))[0], os.path.join(a[0], "kept.grafeo"))
            os.chmod(os.path.join(a[0], "kept.grafeo"), 0o600); print(f"copied. To use it: KEEP_IN={os.path.abspath(a[0])}")
        else: stop(f"I don't know {what!r}. keep.py --help")
    except OSError as e: stop(f"{e.filename or 'the file'}: {e.strerror}. Nothing's been written")
    finally:
        db.close()


if __name__ == "__main__":
    main(sys.argv[1:])
