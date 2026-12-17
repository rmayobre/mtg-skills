"""Rules interaction walkthroughs: which Comprehensive Rules govern a set of cards.

Standard library only, no network. mtg.py registers two commands from here:

  interaction CARD [CARD ...]   Each card's Oracle text, the rules its text and
                                keywords touch, and those rules grouped in the
                                order a walkthrough visits them (priority and
                                the stack, triggers, replacement effects,
                                layers, state-based actions, combat, keywords).
  cite NUMBER [NUMBER ...]      Rules by number plus the rules they point to
                                ("See rule 613.7"), so the model can read a
                                rule's whole neighbourhood in one call.

The card-to-rules matching is a set of plain regular expressions over Oracle
text. It is a reading list, not a rules engine: it suggests where to look and
the model still reads the rules and explains the interaction itself (see
references/interactions.md).

Rule numbers below were checked against the Comprehensive Rules effective
November 6, 2026. If Wizards renumbers a rule, the command still runs: it marks
the number as missing so the model searches for it instead.
"""

from __future__ import annotations

import re
import sys

# ------------------------------------------------------------ walkthrough steps

# The order a walkthrough visits the rules. Each topic below belongs to one step.
STEPS = [
    ("timing", "Casting, activating, priority and the stack"),
    ("triggers", "Triggered abilities"),
    ("resolution", "Resolving: targets, choices and information"),
    ("replacement", "Replacement and prevention effects"),
    ("layers", "Continuous effects and layers"),
    ("sba", "State-based actions"),
    ("combat", "Combat"),
    ("card", "Keywords, keyword actions and card types"),
]
STEP_TITLES = dict(STEPS)

# Rules every multi-card walkthrough leans on: priority passes, the stack
# resolves top first, and state-based actions are checked before priority.
BASELINE = [
    ("timing", "117.4"), ("timing", "405.5"), ("timing", "117.5"),
    ("resolution", "608.2"), ("sba", "704.3"),
]

# Layer names for 613.1 / 613.2 / 613.4, used to spot two cards in one layer.
LAYERS = {
    "1": "layer 1 (copy)", "2": "layer 2 (control)", "3": "layer 3 (text)",
    "4": "layer 4 (type)", "5": "layer 5 (color)", "6": "layer 6 (abilities)",
    "7a": "layer 7a (P/T defining)", "7b": "layer 7b (P/T setting)",
    "7c": "layer 7c (P/T modifying)", "7d": "layer 7d (P/T switching)",
}

# Each topic: (id, step, label, layer or None, regex over normalized text, rules).
# Normalized text is lowercase, reminder text removed, curly quotes straightened,
# and the card's own name replaced by "this" ("When this enters, ...").
_KW_GRANTS = ("flying|first strike|double strike|deathtouch|haste|hexproof|indestructible|lifelink|"
              "menace|reach|trample|vigilance|ward|protection|shroud|defender|flash|islandwalk|"
              "swampwalk|forestwalk|mountainwalk|plainswalk")
TOPICS = [
    # -- timing
    ("activated", "timing", "activated ability ([cost]: [effect])", None,
     r"(^|\n)[^\n\"]{0,80}\{[^}\n]+\}[^\n\":]*: ", ["602.1", "602.2"]),
    ("mana_ability", "timing", "mana ability (doesn't use the stack)", None,
     r": add \{|: add (one|two|three|x) mana|: add mana", ["605.1a", "405.6"]),
    ("cast_trigger", "timing", "cares about casting spells", None,
     r"\bwhenever (you|a player|an opponent) casts?\b", ["601.2", "601.2i"]),
    ("cost_change", "timing", "cost changes or alternative costs", None,
     r"\bcosts? \{[^}]+\} (less|more)|without paying (its|their) mana cost|rather than pay",
     ["601.2f", "118.9"]),
    ("timing_permission", "timing", "timing permission (flash, 'as though')", None,
     r"any time you could cast an instant|as though it had flash|\bas though\b", ["117.1a", "609.4"]),
    # -- triggers
    ("trigger", "triggers", "triggered ability (when/whenever/at)", None,
     r"(^|\n|\. )(when|whenever|at the beginning of|at end of combat)\b",
     ["603.2", "603.3", "603.3b"]),
    ("intervening_if", "triggers", "intervening 'if' clause", None,
     r"(^|\n|\. )(when|whenever|at)\b[^,\n]*, if\b", ["603.4"]),
    ("etb_trigger", "triggers", "enters-the-battlefield trigger", None,
     r"\b(when|whenever)\b[^,\n]*\benters?\b", ["603.6a"]),
    ("ltb_trigger", "triggers", "dies / leaves-the-battlefield trigger (looks back in time)", None,
     r"\b(when|whenever)\b[^,\n]*\b(dies|die|leaves the battlefield|put into (a|your|an opponent's) graveyard from the battlefield)",
     ["603.6c", "603.10a", "700.4"]),
    ("delayed_trigger", "triggers", "delayed triggered ability", None,
     r"at the beginning of the next|at the beginning of (your|the) next|next end step|at end of turn",
     ["603.7"]),
    ("extra_trigger", "triggers", "makes abilities trigger additional times", None,
     r"triggers? an additional time|additional time", ["603.2d"]),
    ("stops_triggers", "triggers", "stops abilities from triggering", None,
     r"(don't|doesn't|can't) cause abilities to trigger|abilities? [^.\n]{0,40}(don't|doesn't|can't) trigger",
     ["603.2", "603.6a"]),
    ("optional_trigger", "triggers", "optional action ('you may' / 'if you do')", None,
     r"\byou may\b|\bif you do\b|\bif you don't\b", ["603.5", "118.12"]),
    # -- resolution
    ("targets", "resolution", "targets (checked again on resolution)", None,
     r"\btargets?\b", ["115.1", "608.2b"]),
    ("counterspell", "resolution", "counters spells or abilities", None,
     r"counter target|counter that|can't be countered", ["701.6", "101.2"]),
    ("counted_info", "resolution", "counts or reads game information once", None,
     r"\bfor each\b|equal to the number|equal to (its|that|the) ", ["608.2h"]),
    ("modal", "resolution", "modal (choose one or more)", None,
     r"\bchoose (one|two|three|one or more|one or both|any number)\b", ["700.2"]),
    ("each_player", "resolution", "several players act or choose (APNAP order)", None,
     r"\beach (player|opponent)\b", ["101.4"]),
    ("copy_spell", "resolution", "copies a spell or ability", None,
     r"\bcopy (target|that|it|this|each)\b[^.\n]*\b(spell|ability|instant|sorcery)|copies of (that|target) (spell|ability)",
     ["707.10"]),
    ("cant", "resolution", "'can't' beats 'can'", None,
     r"\bcan't\b", ["101.2"]),
    # -- replacement / prevention
    ("replacement", "replacement", "replacement effect ('instead')", None,
     r"\binstead\b", ["614.1a", "614.5", "614.6", "616.1"]),
    ("etb_replacement", "replacement", "modifies how a permanent enters", None,
     r"\benters? (tapped|with|as a copy|as)\b|\bas this enters\b|\bas [^.\n]{0,40} enters\b",
     ["614.1c", "614.1d", "614.12"]),
    ("skip", "replacement", "'skip' is a replacement effect", None,
     r"\bskips?\b", ["614.1b", "614.10"]),
    ("prevention", "replacement", "prevention effect", None,
     r"\bprevent\b|can't be prevented", ["615.1", "615.1a", "616.1"]),
    ("redirect", "replacement", "redirects damage", None,
     r"\bis dealt to\b[^.\n]*instead|deals that damage to [^.\n]*instead", ["614.9"]),
    # -- layers
    ("copy_effect", "layers", "copy effect", "1",
     r"\bcopy of\b|\bbecomes? a copy\b|\benters? as a copy\b", ["707.2", "613.2a"]),
    ("control", "layers", "control-changing effect", "2",
     r"\bgains? control\b|\bexchange control\b|\bcontrol of\b[^.\n]*\b(for as long|until)\b",
     ["613.1b", "302.6", "506.4"]),
    ("text_change", "layers", "text-changing effect", "3",
     r"text-changing|change the text|(color|land type) word", ["612.1", "613.1c"]),
    ("type_change", "layers", "type-changing effect", "4",
     r"\bin addition to (its|their) other (types|creature types|land types)\b"
     r"|\b(is|are|becomes?|become) (a|an|artifact|enchantment|land)?\s?[a-z -]*\b(creatures?|artifacts?|lands?|enchantments?|plains|islands?|swamps?|mountains?|forests?)\b"
     r"|\blose all (other )?(card|creature|land) types\b|\bis (a|an) [a-z ]+ with base power",
     ["613.1d", "613.3"]),
    ("land_type", "layers", "sets or adds basic land types", "4",
     r"\b(is|are|becomes?|become) (a |an )?(plains|islands?|swamps?|mountains?|forests?)\b",
     ["305.6", "305.7"]),
    ("color_change", "layers", "color-changing effect", "5",
     r"\b(is|are|becomes?|become) (white|blue|black|red|green|colorless|all colors|the color)\b",
     ["613.1e"]),
    ("ability_change", "layers", "adds or removes abilities", "6",
     r"\b(lose|loses) all abilities\b|\b(gain|gains|have|has|lose|loses) (\"|" + _KW_GRANTS + r")\b",
     ["613.1f"]),
    ("pt_cda", "layers", "characteristic-defining power/toughness", "7a",
     r"\bthis's power (and toughness )?(is|are) (each )?equal|\bthis's toughness is equal",
     ["604.3", "613.4a"]),
    ("pt_set", "layers", "sets base power/toughness", "7b",
     r"\bbase power\b|\b(is|are|becomes?|become) (a |an )?\d+/\d+\b|\bpower and toughness (are )?each equal",
     ["613.4b"]),
    ("pt_modify", "layers", "modifies power/toughness", "7c",
     r"\bgets? [+-]|\bget [+-]|[+-](\d+|x)/[+-](\d+|x)\b",
     ["613.4c"]),
    ("pt_switch", "layers", "switches power and toughness", "7d",
     r"\bswitch[a-z]* [^.\n]*power and toughness", ["613.4d"]),
    ("counters", "layers", "+1/+1 or -1/-1 counters", "7c",
     r"[+-]1/[+-]1 counters?", ["122.1", "613.4c", "704.5q"]),
    ("duration", "layers", "effect with a duration (locked in when it resolves)", None,
     r"\buntil end of turn\b|\buntil your next turn\b|\bfor as long as\b|\bthis turn\b",
     ["611.2a", "611.2b", "611.2c"]),
    # -- state-based actions
    ("damage", "sba", "deals damage", None,
     r"\bdeals? [^.\n]*damage|\bdamage\b", ["120.3", "120.6", "704.5g"]),
    ("toughness_loss", "sba", "can reduce toughness to 0", None,
     r"\bget -|\bgets -|-1/-1|-(\d+|x)/-(\d+|x)", ["704.5f"]),
    ("life", "sba", "life gain or loss", None,
     r"\b(gain|gains|lose|loses|pay) [^.\n]{0,20}\blife\b", ["119.3", "704.5a"]),
    ("poison", "sba", "poison counters", None,
     r"\bpoison counters?\b|\btoxic\b|\binfect\b", ["704.5c"]),
    ("tokens", "sba", "tokens", None,
     r"\btokens?\b", ["111.1", "704.5d"]),
    ("game_loss", "sba", "wins or loses the game", None,
     r"\b(win|wins|lose|loses) the game\b", ["104.3"]),
    ("draw_empty", "sba", "draws or mills many cards", None,
     r"\bdraws? (x|\w+) cards\b|\bmills?\b", ["704.5b"]),
    # -- combat
    ("combat", "combat", "attacking, blocking or combat damage", None,
     r"\battack|\bblock|combat damage|\bcombat\b", ["506.1", "508.1", "509.1", "510.1", "510.2"]),
]
_TOPIC_RE = [(t, re.compile(t[4])) for t in TOPICS]

# Types and layouts that bring their own rules, keyed by lowercase word in the
# type line or the layout column.
TYPE_RULES = {
    "legendary": ("legend rule", ["704.5j"]),
    "aura": ("Aura (attached to what it enchants)", ["303.4", "701.3"]),
    "equipment": ("Equipment", ["301.5", "701.3"]),
    "vehicle": ("Vehicle (crew)", ["301.7"]),
    "planeswalker": ("planeswalker (loyalty)", ["306.1", "606.1", "704.5i"]),
    "battle": ("battle (defense)", ["310"]),
    "saga": ("Saga", ["715"]),
    "class": ("Class", ["717"]),
    "case": ("Case", ["720"]),
    "instant": ("instant timing", ["304.1"]),
    "sorcery": ("sorcery timing", ["307.1"]),
}
LAYOUT_RULES = {
    "split": ("split card", ["709"]),
    "flip": ("flip card", ["710"]),
    "leveler": ("leveler card", ["711"]),
    "transform": ("double-faced card", ["712", "701.27"]),
    "modal_dfc": ("modal double-faced card", ["712"]),
    "meld": ("meld card", ["713", "701.42"]),
    "adventure": ("adventurer card", ["716"]),
    "prototype": ("prototype card", ["719"]),
}

# Keyword actions (rule 701) matched as words in the text. These are left out
# because they match ordinary wording far more often than the keyword action.
_ACTION_SKIP = {"activate", "cast", "play", "counter", "double", "triple", "tap and untap",
                "reveal", "search", "shuffle", "exchange", "vote", "learn"}


def normalize(text: str, names: list[str]) -> str:
    """Lowercase Oracle text with reminder text dropped and the card's own name(s) as 'this'."""
    t = text or ""
    for n in sorted({n for n in names if n}, key=len, reverse=True):
        t = t.replace(n, "this")
        # Legendary cards often refer to themselves by the short name ("Atraxa").
        short = n.split(",")[0]
        if short != n and len(short) > 3:
            t = t.replace(short, "this")
    t = re.sub(r"\([^)]*\)", "", t)
    return t.lower().replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')


def keyword_rules(rules, keywords: list[str]) -> list[tuple[str, str]]:
    """(keyword, rule number) for keywords whose 702 / 701 heading is in the rules."""
    headings = {}
    for e in rules.entries:
        if e["kind"] == "rule" and e["number"][:4] in ("702.", "701."):
            headings.setdefault(e["text"].strip().lower(), e["number"])
    out = []
    for kw in keywords:
        number = headings.get(kw.strip().lower())
        if number:
            out.append((kw.strip(), number))
    return out


def action_rules(rules, text: str) -> list[tuple[str, str]]:
    """Keyword actions (701.x headings like Sacrifice, Exile, Proliferate) named in the text."""
    out = []
    for e in rules.entries:
        if e["kind"] != "rule" or not e["number"].startswith("701.") or e["number"] == "701.1":
            continue
        word = e["text"].strip().lower()
        if word in _ACTION_SKIP or not word or len(word) > 30:
            continue
        # "exile" matches exiles/exiled, "sacrifice" sacrificed, "create" creates.
        if re.search(r"\b" + re.escape(word) + r"(s|d|ed|es|ing)?\b", text):
            out.append((e["text"].strip(), e["number"]))
    return out


def analyze_card(rules, rec: dict) -> dict:
    """Topics and rule numbers for one card record from mtg.card_record()."""
    faces = rec["faces"]
    names = [rec["name"]] + [f.get("face_name") for f in faces]
    hooks = []  # {"topic", "step", "label", "layer", "rules"}
    seen = set()

    def add(topic, step, label, layer, numbers):
        if topic in seen:
            return
        seen.add(topic)
        hooks.append({"topic": topic, "step": step, "label": label, "layer": layer, "rules": list(numbers)})

    for f in faces:
        text = normalize(f.get("text") or "", names)
        for (tid, step, label, layer, _, numbers), rx in _TOPIC_RE:
            if rx.search(text):
                add(tid, step, label, layer, numbers)
        for word, number in action_rules(rules, text):
            add("action:" + word.lower(), "card", f"keyword action: {word}", None, [number])
        type_words = re.findall(r"[a-z]+", (f.get("type_line") or "").lower())
        for word in type_words:
            if word in TYPE_RULES:
                label, numbers = TYPE_RULES[word]
                add("type:" + word, "card" if word not in ("legendary",) else "sba", label, None, numbers)
    layout = (faces[0].get("layout") or "normal").lower() if faces else "normal"
    if layout in LAYOUT_RULES:
        label, numbers = LAYOUT_RULES[layout]
        add("layout:" + layout, "card", label, None, numbers)
    keywords = [k for k in (faces[0].get("keywords") or "").split(",") if k.strip()] if faces else []
    for kw, number in keyword_rules(rules, keywords):
        add("keyword:" + kw.lower(), "card", f"keyword: {kw}", None, [number])
        if kw.lower() in ("first strike", "double strike"):
            add("first_strike_step", "combat", "first-strike damage step", None, ["510.4"])
        if kw.lower() == "deathtouch":
            add("deathtouch_sba", "sba", "deathtouch destroys as a state-based action", None, ["704.5h"])
        if kw.lower() == "indestructible":
            add("indestructible_sba", "sba", "indestructible ignores lethal damage", None, ["702.12b"])
    return {"name": rec["name"], "hooks": hooks}


def shared_notes(analyses: list[dict]) -> list[dict]:
    """Things two or more cards have in common that change how the walkthrough goes."""
    notes = []
    by_layer: dict[str, list[str]] = {}
    for a in analyses:
        for h in a["hooks"]:
            if h["layer"]:
                by_layer.setdefault(h["layer"], [])
                if a["name"] not in by_layer[h["layer"]]:
                    by_layer[h["layer"]].append(a["name"])
    for layer in sorted(by_layer):
        names = by_layer[layer]
        if len(names) > 1:
            notes.append({
                "note": f"{' and '.join(names)} both apply in {LAYERS[layer]}: order them by timestamp "
                        "unless one effect depends on the other (dependency wins).",
                "rules": ["613.7", "613.8a", "613.8b"],
            })
    layered = [a["name"] for a in analyses if any(h["layer"] for h in a["hooks"])]
    if len(by_layer) > 1 and len(layered) > 1:
        notes.append({
            "note": "The cards' effects apply in different layers: apply lower layers first, and an effect "
                    "that started applying in an earlier layer keeps applying in later layers.",
            "rules": ["613.1", "613.6"],
        })

    def with_topic(*prefixes):
        return [a["name"] for a in analyses
                if any(h["topic"].startswith(prefixes) for h in a["hooks"])]

    repl = with_topic("replacement", "etb_replacement", "prevention", "skip", "redirect")
    if len(repl) > 1:
        notes.append({
            "note": f"{' and '.join(repl)} can each replace the same event: the affected object's controller "
                    "(or the affected player) picks the order, one at a time, and each applies only once.",
            "rules": ["616.1", "616.1e", "616.1f", "614.5"],
        })
    trig = with_topic("trigger")
    if len(trig) > 1:
        notes.append({
            "note": f"{' and '.join(trig)} can trigger off the same event: each player puts their triggers on "
                    "the stack in any order they choose, active player first (APNAP), so the last one put on "
                    "resolves first.",
            "rules": ["603.3b", "101.4"],
        })
    if repl and trig and len(analyses) > 1:
        notes.append({
            "note": "A replaced event never happens: abilities that trigger on the original event (dies, "
                    "is put into a graveyard, would draw) don't trigger, though the modified event can "
                    "trigger other abilities.",
            "rules": ["614.6", "603.2g"],
        })
    if with_topic("ltb_trigger") and len(analyses) > 1:
        notes.append({
            "note": "A leaves-the-battlefield trigger 'looks back in time': it sees the game as it was just "
                    "before the event, including other permanents that left at the same time.",
            "rules": ["603.10a"],
        })
    if with_topic("etb_replacement") and with_topic("etb_trigger") and len(analyses) > 1:
        notes.append({
            "note": "'Enters with' / 'as ... enters' effects are replacement effects applied before the "
                    "permanent is on the battlefield; 'when ... enters' abilities trigger afterward.",
            "rules": ["614.1c", "614.12", "603.6a", "603.6d"],
        })
    return notes


def walkthrough(rules, records: list[dict]) -> dict:
    """The full analysis for `interaction`, ready to print or dump as JSON."""
    analyses = [analyze_card(rules, r) for r in records]
    notes = shared_notes(analyses)
    # step -> number -> reasons (labels with card names)
    picked: dict[str, dict[str, list[str]]] = {s: {} for s, _ in STEPS}

    def pick(step, number, reason):
        reasons = picked[step].setdefault(number, [])
        if reason not in reasons:
            reasons.append(reason)

    if len(records) > 1:
        for step, number in BASELINE:
            pick(step, number, "every interaction")
    for a in analyses:
        for h in a["hooks"]:
            for n in h["rules"]:
                pick(h["step"], n, f"{a['name']}: {h['label']}")
    for note in notes:
        for n in note["rules"]:
            step = "layers" if n.startswith("613") else (
                "replacement" if n.startswith(("614", "616")) else (
                    "triggers" if n.startswith("603") else "resolution"))
            pick(step, n, "shared: " + note["note"].split(":")[0])

    steps = []
    for step, title in STEPS:
        entries = []
        for number in sorted(picked[step], key=_sort_key):
            e = rules.by_number.get(number)
            entries.append({
                "number": number,
                "text": e["text"] if e else None,
                "missing": e is None,
                "why": picked[step][number],
            })
        if entries:
            steps.append({"step": step, "title": title, "rules": entries})
    return {
        "effective": rules.effective,
        "cards": [{"name": r["name"], "faces": r["faces"], "rulings": r.get("rulings"),
                   "hooks": a["hooks"]} for r, a in zip(records, analyses)],
        "shared": notes,
        "steps": steps,
    }


def _sort_key(number: str):
    """'613.1d' -> (613, 1, 'd') so 613.10 sorts after 613.9."""
    m = re.match(r"(\d+)(?:\.(\d+)([a-z]?))?", number)
    if not m:
        return (9999, 0, number)
    return (int(m.group(1)), int(m.group(2) or 0), m.group(3) or "")


# --------------------------------------------------------------- cross-references

# "See rule 613.7", "rules 614.1c–d", "rules 601.2a–h", "see section 8"
REF_RE = re.compile(r"\brules?\s+(\d{3}(?:\.\d+[a-z]?)?)(?:\s*[\u2013-]\s*(\d{3}\.\d+[a-z]?|[a-z]\b))?")


def references(text: str) -> list[str]:
    """Rule numbers a rule's text points to, in order, with letter ranges expanded."""
    out = []
    for m in REF_RE.finditer(text):
        start, end = m.group(1), m.group(2)
        found = [start]
        if end and len(end) == 1 and start[-1].isalpha():
            # "614.1c–d" -> 614.1c, 614.1d
            base = start[:-1]
            found = [base + chr(c) for c in range(ord(start[-1]), ord(end) + 1)]
        elif end:
            found.append(end)
        for n in found:
            if n not in out:
                out.append(n)
    return out


def cite(rules, numbers: list[str], follow: int = 1) -> list[dict]:
    """Rules by number with their subrules, then rules they reference, `follow` levels deep.

    A referenced section (three digits, like 613) adds only its heading: whole
    sections can be hundreds of rules. Each entry gets "via" naming the rule
    that pointed to it (None for the ones asked for).
    """
    from rules import normalize_number  # sibling module

    out, seen = [], set()
    frontier = [(normalize_number(n), None) for n in numbers]
    for depth in range(follow + 1):
        nxt = []
        for number, via in frontier:
            if number in seen:
                continue
            seen.add(number)
            entry = rules.by_number.get(number)
            if entry is None:
                out.append({"number": number, "kind": None, "text": None, "missing": True, "via": via})
                continue
            group = [entry] if (via and entry["kind"] in ("section", "chapter")) else rules.lookup(number)
            if not via and entry["kind"] == "section":
                group = rules.lookup(number)
            for e in group:
                seen.add(e["number"])
                out.append(dict(e, via=via, missing=False))
                if depth < follow:
                    nxt += [(n, e["number"]) for n in references(e["text"]) if n not in seen]
        frontier = nxt
    return out


# ----------------------------------------------------------------------- commands

_host = None  # the mtg module, set by register(); gives card lookups and output helpers


def _first_line(text: str, width: int = 200) -> str:
    line = text.split("\n")[0]
    return line if len(line) <= width else line[:width - 3].rstrip() + "..."


def cmd_interaction(conn, args):
    h = _host
    rules = h.load_rules(args.rules)
    if not args.cards:
        raise h.UsageError("Give one or more card names, quoted: interaction \"Blood Moon\" \"Urborg, Tomb of Yawgmoth\"")
    names = []
    for raw in args.cards:
        name = h.resolve_name(conn, raw)
        if name not in names:
            names.append(name)
    records = [h.card_record(conn, n, with_rulings=True) for n in names]
    data = walkthrough(rules, records)

    out = [f"Rules interaction: {' + '.join(names)}",
           f"Comprehensive Rules effective {rules.effective or 'date unknown'}"]
    for card in data["cards"]:
        out += ["", "=" * 40]
        for i, f in enumerate(card["faces"]):
            if i:
                out.append("----")
            out.extend(h.format_face(f))
        rulings = card["rulings"] or []
        if args.rulings:
            out.append(f"Rulings ({len(rulings)}):")
            out.extend(f"  {r['date']}: {r['text']}" for r in rulings)
        elif rulings:
            out.append(f"Rulings: {len(rulings)} (add --rulings, or run: card \"{card['name']}\" --rulings)")
        if card["hooks"]:
            out.append("Rules hooks: " + "; ".join(
                f"{x['label']} ({', '.join(x['rules'])})" for x in card["hooks"]))
        else:
            out.append("Rules hooks: none found in the text; search the rules for its wording.")
    if data["shared"]:
        out += ["", "Where the cards meet"]
        out += [f"- {n['note']} ({', '.join(n['rules'])})" for n in data["shared"]]
    out += ["", "Rules to read, in walkthrough order"]
    for i, step in enumerate(data["steps"], 1):
        out.append(f"{i}. {step['title']}")
        for r in step["rules"]:
            if r["missing"]:
                out.append(f"   {r['number']}  (not in these rules; it may have been renumbered: search with `rules WORDS`)")
            else:
                out.append(f"   {r['number']}  {_first_line(r['text'])}")
            if args.why:
                out.append(f"          why: {'; '.join(r['why'])}")
    out += ["", "Next: read the rules above in full (`cite NUMBER ... --follow 1`), then walk through the "
                "interaction as references/interactions.md describes. These are leads from the card text, "
                "not a ruling."]
    h.emit(args, data, "\n".join(out))


def cmd_cite(conn, args):
    h = _host
    rules = h.load_rules(args.rules)
    found = cite(rules, args.numbers, args.follow)
    header = f"Comprehensive Rules (effective {rules.effective or 'date unknown'})"
    out = [header]
    last_via = object()
    for e in found:
        if e["via"] != last_via and e["via"]:
            out += ["", f"-- referenced by {e['via']}"]
        last_via = e["via"]
        if e["missing"]:
            out += ["", f"{e['number']}  (no such rule in these rules; try `rules WORDS`)"]
        else:
            out += ["", h.format_rule(e)]
    h.emit(args, {"effective": rules.effective, "rules": found}, "\n".join(out))


def register(sub, common, host) -> None:
    """Add the interaction and cite commands to mtg.py's argument parser."""
    global _host
    _host = host

    p = sub.add_parser("interaction", parents=[common],
                       help="Rules reading list for how cards interact (Oracle text, rulings, rule numbers)",
                       description="Prints each card's Oracle text and the Comprehensive Rules its text, "
                                   "keywords and types touch, grouped in walkthrough order: priority and "
                                   "the stack, triggers, resolution, replacement effects, layers, "
                                   "state-based actions, combat, keywords. Notes where the cards meet "
                                   "(same layer, competing replacement effects, simultaneous triggers).")
    p.add_argument("cards", nargs="+", help="Card names; quote names with spaces or commas")
    p.add_argument("--rulings", action="store_true", help="Print each card's rulings in full")
    p.add_argument("--why", action="store_true", help="Say which card and topic pulled in each rule")
    p.set_defaults(func=cmd_interaction)

    # Rules only: like `rules`, it doesn't need the card database.
    p = sub.add_parser("cite", parents=[common], help="Rules by number plus the rules they refer to",
                       description="Prints each rule with its subrules, then follows 'See rule ...' "
                                   "references --follow levels deep (default 1; 0 to turn off). "
                                   "Referenced sections add only their heading.")
    p.add_argument("numbers", nargs="+", help="Rule numbers: 613.8, 704.5g, 616")
    p.add_argument("--follow", type=int, default=1, help="Levels of references to follow (default 1)")
    p.set_defaults(func=cmd_cite, needs_db=False)


if __name__ == "__main__":  # pragma: no cover - run through mtg.py
    sys.exit("Run this through mtg.py: python3 scripts/mtg.py interaction CARD [CARD ...]")
