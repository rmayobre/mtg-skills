"""Goldfishing: play a deck alone over many games and report how it runs.

Standard library only, offline. goldfish_cards.py reads each card's Oracle text
into a small model; this module shuffles, mulligans, plays lands, casts spells
and attacks an opponent who does nothing. Use it for questions averages can't
answer: how often the deck stumbles on lands or colors, when the commander
comes down, which cards rot in hand, how fast it wins when left alone.

    import goldfish
    deck = goldfish.SimDeck(library=[SimCard, ...], commanders=[SimCard])
    result = goldfish.simulate(deck, goldfish.Settings(games=1000))

The `goldfish` command (registered in mtg.py) prints the report. For the
player's rules of thumb and the limits of the model see references/goldfish.md.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import sqrt
from typing import Dict, List, Optional, Sequence, Tuple

import goldfish_cards as gc
from goldfish_cards import ANY, BIT, SimCard

# Commander-style formats that are normally played with three or more players.
MULTIPLAYER_FORMATS = {"commander", "paupercommander", "predh", "oathbreaker"}
STARTING_LIFE = {"commander": 40, "paupercommander": 30, "predh": 40, "brawl": 25, "standardbrawl": 25}
COMMANDER_DAMAGE_FORMATS = {"commander", "predh", "duel"}

POPCOUNT = [bin(i).count("1") for i in range(64)]
COLOR_OF = {v: k for k, v in BIT.items()}


@dataclass
class Settings:
    games: int = 5000
    turns: int = 10
    seed: int = 1
    on_draw: bool = False
    multiplayer: bool = False      # the first player draws on turn 1 (rule 103.8c)
    free_mulligan: bool = False    # first mulligan costs no card (rule 103.5c)
    mulligans: bool = True
    keep: Tuple[int, int] = (2, 5)  # lands in a seven-card hand worth keeping
    commander_deck: bool = False
    life: int = 20
    commander_damage: bool = False
    watch: Tuple[str, ...] = ()


@dataclass
class SimDeck:
    library: List[SimCard]
    commanders: List[SimCard] = field(default_factory=list)
    pips: Dict[int, float] = field(init=False, default_factory=dict)  # color bit -> share of the deck's pips x 10

    def __post_init__(self) -> None:
        totals: Counter = Counter()
        for c in self.library + self.commanders:
            for p in c.pips:
                for bit in COLOR_OF:
                    if p & bit:
                        totals[bit] += 1
        size = max(1, sum(totals.values()))
        self.pips = {bit: 10.0 * n / size for bit, n in totals.items()}


# ----------------------------------------------------------------- paying mana

def can_pay(card: SimCard, pool: Sequence[int]) -> bool:
    if len(pool) < card.cost:
        return False
    for colors, need in card.checks:
        if sum(1 for u in pool if u & colors) < need:
            return False
    return True


def pay(card: SimCard, pool: List[int], extra: int = 0) -> List[int]:
    """The pool after paying for the card (which can_pay must allow) plus `extra` generic mana.

    Pips are matched to units with augmenting paths, trying the least flexible
    units first; generic mana then takes the least flexible units left.
    """
    order = sorted(range(len(pool)), key=lambda i: POPCOUNT[pool[i]])
    owner: Dict[int, int] = {}  # unit index -> pip index

    def assign(pip: int, tried: set) -> bool:
        for i in order:
            if pool[i] & card.pips[pip] and i not in tried:
                tried.add(i)
                if i not in owner or assign(owner[i], tried):
                    owner[i] = pip
                    return True
        return False

    for pip in range(len(card.pips)):
        assign(pip, set())
    generic = card.cost - len(card.pips) + extra
    # Colorless units first: a colored spell can't use them.
    rest = sorted((i for i in order if i not in owner), key=lambda i: (POPCOUNT[pool[i] & ANY], POPCOUNT[pool[i]]))
    used = set(owner) | set(rest[:generic])
    return [u for i, u in enumerate(pool) if i not in used]


# --------------------------------------------------------------------- one game

class Game:
    """One solo game. `log` collects a play-by-play when given a list."""

    def __init__(self, deck: SimDeck, settings: Settings, rng: random.Random, log: Optional[list] = None):
        self.s, self.rng, self.log = settings, rng, log
        self.deck = deck
        self.command = list(deck.commanders)
        self.turn = 0
        self.lands: List[SimCard] = []
        self.sources: List[SimCard] = []   # nonland mana producers in play
        self.recurring: List[SimCard] = []
        self.treasure: List[int] = []      # one-shot mana
        self.creatures: List[Tuple[SimCard, int, int, bool]] = []  # card, power, turn it arrived, commander
        self.tokens: List[Tuple[int, int]] = []  # power, turn made
        self.pool: List[int] = []
        self.spent = 0
        self.damage = 0
        self.commander_damage: Counter = Counter()
        self.land_plays = 0
        self.drawn_on: List[Tuple[SimCard, int]] = []
        self.cast_on: List[Tuple[SimCard, int]] = []
        self.commander_turns: Dict[str, int] = {}
        self.castable_on: Dict[str, int] = {}
        self.kill_turn: Optional[int] = None
        self.color_short: Counter = Counter()  # color -> turns a card was stuck on it (turns 2-5)
        self.color_stuck_turns: List[int] = []
        self.rows: List[dict] = []
        self.mulligans = 0
        self._opening_hand()

    def note(self, text: str) -> None:
        if self.log is not None:
            self.log.append(text)

    # ---- opening hand

    def _opening_hand(self) -> None:
        while True:
            library = list(self.deck.library)
            self.rng.shuffle(library)
            hand = [library.pop() for _ in range(min(7, len(library)))]
            paid = max(0, self.mulligans - (1 if self.s.free_mulligan else 0))
            if not self.s.mulligans or paid >= 3 or self.keepable(hand):
                break
            self.mulligans += 1
        for _ in range(paid):
            library.insert(0, hand.pop(self.worst(hand, opening=True)))
        self.library, self.hand, self.paid_mulligans = library, hand, paid
        self.kept_lands = sum(c.is_land for c in hand)
        self.drawn_on += [(c, 0) for c in hand]
        if self.log is not None:
            self.note(f"Opening hand ({len(hand)}{f', {self.mulligans} mulligan(s)' if self.mulligans else ''}): "
                      + ", ".join(c.name for c in sorted(hand, key=lambda c: (not c.is_land, c.cost))))

    def keepable(self, hand: List[SimCard]) -> bool:
        low, high = self.s.keep
        lands = sum(c.is_land for c in hand)
        if lands < low:  # spell // land cards can stand in for lands
            lands = min(low, lands + sum(1 for c in hand if c.land_back))
        if lands < low and self.s.commander_deck and lands == low - 1 and lands >= 2:
            return any(c.is_mana and c.castable and c.cost <= 2 for c in hand)
        return low <= lands <= high

    def worst(self, hand: List[SimCard], opening: bool = False) -> int:
        """Index of the card to put on the bottom or discard."""
        lands = sum(c.is_land for c in hand)
        spare_land = lands > 3 if opening else lands + len(self.lands) > 7 and lands > 0
        if spare_land:
            return next(i for i, c in enumerate(hand) if c.is_land)
        spells = [i for i, c in enumerate(hand) if not c.is_land]
        if not spells:
            return 0
        return max(spells, key=lambda i: (not hand[i].castable, hand[i].cost))

    # ---- helpers

    def draw(self, n: int) -> None:
        for _ in range(n):
            if not self.library:
                return
            card = self.library.pop()
            self.hand.append(card)
            self.drawn_on.append((card, self.turn))

    def land_units(self, card: SimCard) -> Tuple[int, ...]:
        if card.min_lands and len(self.lands) < card.min_lands:
            return ()
        return card.mana

    def enters_tapped(self, card: SimCard) -> bool:
        """Whether a land not yet in play would enter tapped now."""
        rule, others = card.tapped, self.lands
        if not rule:
            return False
        if rule == "unless_fewer":
            return len(others) > card.tapped_n
        if rule == "unless_more":
            return len(others) < card.tapped_n
        if rule == "unless_basics":
            return sum(c.is_basic for c in others) < card.tapped_n
        if rule == "unless_type":
            return not any(c.subtypes & card.tapped_types for c in others)
        if rule == "unless_reveal":
            return not any(c.is_land and c is not card and c.subtypes & card.tapped_types for c in self.hand)
        if rule == "unless_multiplayer":
            return not self.s.multiplayer
        return True

    def color_need(self, mask: int) -> float:
        """How much the deck wants another source of these colors: pips in hand count most."""
        want = 0.0
        for bit, pips in self.deck.pips.items():
            if mask & bit:
                have = sum(1 for c in self.lands if any(u & bit for u in c.mana))
                in_hand = sum(1 for c in self.hand + self.command for p in c.pips if p & bit)
                want += (pips + 3 * in_hand) / (1 + have) ** 2
        return want

    def find_land(self, fetch: gc.Fetch) -> Optional[SimCard]:
        """Take the most useful matching land out of the library."""
        options = {c.name: c for c in self.library if c.is_land and fetch.matches(c)}
        if not options:
            return None
        best = max(options.values(), key=lambda c: (self.color_need(gc.union([c.mana])), c.name))
        self.library.remove(best)
        return best

    # ---- lands

    def fetch_mask(self, card: SimCard) -> int:
        return gc.union([c.mana for c in self.library if c.is_land and card.fetchland.matches(c)])

    def choose_land(self) -> Optional[SimCard]:
        options = {c.name: c for c in self.hand if c.is_land}
        if not options:
            # Spell // land cards are played as lands only while the deck needs them.
            options = {c.name: c for c in self.hand if c.land_back} if len(self.lands) < 4 else {}
        if len(options) <= 1:
            return next(iter(options.values()), None)
        spells = [c for c in self.hand + self.command if not c.is_land and c.castable and not c.held]
        baseline = self.best_spend(spells, self.pool)

        def value(card: SimCard):
            land = card.land_back or card
            tapped = self.enters_tapped(land)
            units = (self.fetch_mask(land),) if land.fetchland else self.land_units(land)
            now = baseline if tapped else self.best_spend(spells, self.pool + list(units))
            stranded = len(self.lands) < max(land.sac_lands, int(land.bounce))
            # Spend the most mana now; if equal, play the tapped land while it costs nothing.
            return (not stranded, now, tapped, self.color_need(gc.union([units])) + len(units), card.name)

        return max(options.values(), key=value)

    def best_spend(self, spells: List[SimCard], pool: List[int]) -> int:
        return max((c.cost + 1 for c in spells if can_pay(c, pool)), default=0)

    def play_land(self) -> bool:
        card = self.choose_land()
        if card is None:
            return False
        land = card.land_back or card
        tapped = self.enters_tapped(land)
        self.hand.remove(card)
        name = card.name
        if land.fetchland:
            found = self.find_land(land.fetchland)
            if found is None:
                self.note(f"  land: {name} (nothing to fetch)")
                return True
            tapped = tapped or self.enters_tapped(found)
            name, land = f"{name} for {found.name}", found
        if land.bounce and self.lands:
            back = min(self.lands, key=lambda c: (len(c.mana), not c.is_basic))
            self.lands.remove(back)
            self.hand.append(back)
            name += f" (returning {back.name})"
        for _ in range(min(land.sac_lands, len(self.lands))):
            self.lands.remove(min(self.lands, key=lambda c: (len(c.mana), not c.is_basic)))
        self.add_land(land, tapped)
        self.note(f"  land: {name}{' (tapped)' if tapped else ''}")
        return True

    def add_land(self, land: SimCard, tapped: bool) -> None:
        self.lands.append(land)
        if not tapped:
            self.pool += self.land_units(land)

    # ---- spells

    def affordable(self, card: SimCard) -> int:
        """How many Treasures are needed to cast this now, or -1."""
        if can_pay(card, self.pool):
            return 0
        for k in range(1, len(self.treasure) + 1):
            if can_pay(card, self.pool + self.treasure[:k]):
                return k
        return -1

    def pick_spell(self) -> Optional[Tuple[SimCard, bool]]:
        """The next card to cast: free mana, the commander, ramp while mana is short, then the most expensive."""
        total = sum(len(self.land_units(c)) for c in self.lands) + sum(len(c.mana) for c in self.sources)
        best, best_key = None, None
        seen = set()
        for from_command, cards in ((True, self.command), (False, self.hand)):
            for c in cards:
                if c.is_land or not c.castable or c.held or c.is_ritual or c.name in seen:
                    continue
                seen.add(c.name)
                k = self.affordable(c)
                if k < 0:
                    continue
                if c.x and len(self.pool) < c.cost + 2 * c.x:
                    continue  # wait for X = 2
                gain = len(c.on_cast.ritual) + (len(c.mana) if c.mana_immediate else 0)
                if c.cost == 0 or gain >= c.cost:
                    rank = 0
                elif c.x:
                    rank = 5  # last, with everything that is left
                elif from_command:
                    rank = 1
                elif c.is_mana and total < 6:
                    rank = 2
                else:
                    rank = 3
                key = (rank, k > 0 and rank != 1, -c.cost, not c.on_cast.draw, c.name)
                if best_key is None or key < best_key:
                    best, best_key = (c, from_command), key
        return best

    def try_ritual(self) -> bool:
        """Cast a ritual only when it lets another card in hand be cast."""
        for r in self.hand:
            if not (r.is_ritual and r.castable and can_pay(r, self.pool)):
                continue
            after = pay(r, self.pool) + list(r.on_cast.ritual)
            if any(can_pay(c, after) for c in self.hand + self.command
                   if c is not r and not c.is_land and c.castable and not c.held and not c.is_ritual and not c.x
                   and self.affordable(c) < 0):
                self.cast(r, False)
                return True
        return False

    def cast(self, card: SimCard, from_command: bool) -> None:
        k = self.affordable(card)
        pool = self.pool + self.treasure[:k]
        x = (len(pool) - card.cost) // card.x if card.x else 0
        self.treasure = self.treasure[k:]
        self.pool = pay(card, pool, x * card.x)
        self.spent += card.cost + x * card.x
        (self.command if from_command else self.hand).remove(card)
        self.cast_on.append((card, self.turn))
        if from_command:
            self.commander_turns.setdefault(card.name, self.turn)
        before = len(self.hand)
        if card.is_permanent:
            if card.mana:
                self.sources.append(card)
                if card.mana_immediate:
                    self.pool += card.mana
            self.treasure += card.one_shot
            if card.each_turn:
                self.recurring.append(card)
            if card.is_creature and not card.leaves:
                self.creatures.append((card, card.power + (x if card.power_x else 0), self.turn, from_command))
            self.land_plays += card.extra_land_drops
        got = self.resolve(card.on_cast, x)
        if self.log is not None:
            drew = len(self.hand) - before
            extra = got + ([f"hand {drew:+d}"] if drew else [])
            self.note(f"  cast {card.name}{f' with X={x}' if card.x else ''}{' from the command zone' if from_command else ''}"
                      + (f" ({', '.join(extra)})" if extra else ""))

    def resolve(self, eff: gc.Effect, x: int = 0) -> List[str]:
        """Apply an effect. Returns words for the log."""
        did = []
        for _ in range(eff.ramp):
            land = self.find_land(eff.fetch)
            if land:
                self.add_land(land, eff.ramp_tapped or self.enters_tapped(land))
                did.append(f"finds {land.name}")
        for _ in range(eff.land_to_hand):
            land = self.find_land(eff.fetch)
            if land:
                self.hand.append(land)
                self.drawn_on.append((land, self.turn))
        if eff.new_hand:
            self.hand.clear()
        self.draw(eff.draw + (x if eff.draw_x else 0))
        for _ in range(min(eff.discard, len(self.hand))):
            self.hand.pop(self.worst(self.hand))
        self.treasure += [ANY] * eff.treasure
        self.pool += eff.ritual
        self.land_plays += eff.land_drops
        self.damage += eff.damage
        if eff.damage:
            did.append(f"{eff.damage} damage")
        if eff.tokens:
            self.tokens.append((eff.tokens, self.turn))
            did.append(f"{eff.tokens} power of tokens")
        return did

    # ---- turns

    def play(self) -> "Game":
        for _ in range(self.s.turns):
            self.take_turn()
        return self

    def take_turn(self) -> None:
        self.turn += 1
        t = self.turn
        self.note(f"Turn {t}")
        self.spent = 0
        self.pool = [u for c in self.lands for u in self.land_units(c)] + [u for c in self.sources for u in c.mana]
        self.land_plays = 1 + sum(c.extra_land_drops for c, _ in self.cast_on if c.is_permanent)
        cast_before = len(self.cast_on)
        for card in self.recurring:
            self.resolve(card.each_turn)
        if t > 1 or self.s.on_draw or self.s.multiplayer:
            self.draw(1)
            if self.log is not None and self.drawn_on:
                self.note(f"  draw: {self.drawn_on[-1][0].name}")

        stuck_checked = False
        while True:
            if self.land_plays > 0 and self.play_land():
                self.land_plays -= 1
                continue
            if not stuck_checked:
                stuck_checked = True
                self.check_colors()
            choice = self.pick_spell()
            if choice:
                self.cast(*choice)
            elif not self.try_ritual():
                break

        # Attack with everything that isn't summoning sick or needed for mana.
        for card, power, since, is_commander in self.creatures:
            if power and not card.mana and (since < t or card.haste):
                self.damage += power
                if is_commander:
                    self.commander_damage[card.name] += power
        self.damage += sum(p for p, since in self.tokens if since < t)
        if self.kill_turn is None and (
                self.damage >= self.s.life
                or self.s.commander_damage and max(self.commander_damage.values(), default=0) >= 21):
            self.kill_turn = t
        mana = sum(len(self.land_units(c)) for c in self.lands) + sum(len(c.mana) for c in self.sources)
        self.rows.append({
            "lands": len(self.lands), "mana": mana, "spent": self.spent, "hand": len(self.hand),
            "spells": len(self.cast_on) - cast_before, "damage": self.damage,
            "empty": not any(not c.is_land for c in self.hand) and len(self.pool) >= 2,
            "flooded": 2 * sum(c.is_land for c, _ in self.drawn_on) > len(self.drawn_on),
        })
        self.note(f"  end: {len(self.lands)} lands, {self.spent} mana spent, {len(self.hand)} cards in hand"
                  + (f", {self.damage} total damage" if self.damage else ""))
        while len(self.hand) > 7:
            gone = self.hand.pop(self.worst(self.hand))
            self.note(f"  discard: {gone.name}")

    def check_colors(self) -> None:
        """Before spending anything: what is castable, and is a card stuck on color alone?"""
        pool = self.pool + self.treasure
        stuck = False
        for c in self.hand + self.command:
            if c.is_land or not c.castable:
                continue
            if can_pay(c, pool):
                self.castable_on.setdefault(c.name, self.turn)
            elif len(pool) >= c.cost and 2 <= self.turn <= 5:
                stuck = True
                for colors, need in c.checks:
                    if colors in COLOR_OF and sum(1 for u in pool if u & colors) < need:
                        self.color_short[COLOR_OF[colors]] += 1
        if stuck:
            self.color_stuck_turns.append(self.turn)


# ------------------------------------------------------------------- many games

def simulate(deck: SimDeck, settings: Settings, log_games: int = 0) -> dict:
    """Play settings.games games and summarize them. The same seed gives the same result."""
    rng = random.Random(settings.seed)
    n, turns = settings.games, settings.turns
    sums = [Counter() for _ in range(turns)]
    on_curve = [0] * turns
    kept, mulls = Counter(), Counter()
    screw = flood = empty = color_games = 0
    short_games: Counter = Counter()
    commander: Dict[str, Counter] = {c.name: Counter() for c in deck.commanders}
    kills: Counter = Counter()
    cards = defaultdict(lambda: [0, 0, 0.0])  # drawn, cast, turns waited
    watch = {name: {"drawn": Counter(), "castable": Counter(), "cast": Counter()} for name in settings.watch}
    logs = []
    screw_turn, flood_turn = min(4, turns), min(6, turns)

    for i in range(n):
        log: Optional[list] = [] if i < log_games else None
        g = Game(deck, settings, rng, log).play()
        if log is not None:
            logs.append(log)
        kept[g.kept_lands] += 1
        mulls[g.mulligans] += 1
        for t, row in enumerate(g.rows):
            for k in ("lands", "mana", "spent", "hand", "spells", "damage"):
                sums[t][k] += row[k]
            on_curve[t] += row["lands"] >= t + 1
        screw += g.rows[screw_turn - 1]["lands"] <= screw_turn - 2
        flood += g.rows[flood_turn - 1]["flooded"]
        empty += g.rows[flood_turn - 1]["empty"]
        color_games += bool(g.color_stuck_turns)
        for color in g.color_short:
            short_games[color] += 1
        for name, turn in g.commander_turns.items():
            commander[name][turn] += 1
        if g.kill_turn:
            kills[g.kill_turn] += 1
        # Pair each drawn copy with the first cast of the same card after it.
        casts = defaultdict(list)
        for c, turn in g.cast_on:
            casts[c.name].append(turn)
        for c, turn in g.drawn_on:
            if c.is_land:
                continue
            stat = cards[c.name]
            stat[0] += 1
            if casts[c.name]:
                stat[1] += 1
                stat[2] += max(0, casts[c.name].pop(0) - max(turn, 1))
            else:
                stat[2] += turns - max(turn, 1) + 1
        if watch:
            first_draw: Dict[str, int] = {}
            first_cast: Dict[str, int] = {}
            for c, turn in g.drawn_on:
                first_draw.setdefault(c.name, turn)
            for c, turn in g.cast_on:
                first_cast.setdefault(c.name, turn)
            for name, w in watch.items():
                for key, found in (("drawn", first_draw), ("castable", g.castable_on), ("cast", first_cast)):
                    if name in found:
                        w[key][found[name]] += 1

    def by_turn(counter: Counter) -> List[float]:
        """Share of games in which it happened by each turn."""
        total, out = counter.get(0, 0), []
        for t in range(1, turns + 1):
            total += counter.get(t, 0)
            out.append(round(total / n, 4))
        return out

    def median(counter: Counter) -> Optional[int]:
        return next((t for t, p in enumerate(by_turn(counter), 1) if p >= 0.5), None)

    return {
        "games": n, "turns": turns, "seed": settings.seed,
        "deck_size": len(deck.library), "lands_in_deck": sum(c.is_land for c in deck.library),
        "opening": {
            "mulligans": {str(k): round(v / n, 4) for k, v in sorted(mulls.items())},
            "average_mulligans": round(sum(k * v for k, v in mulls.items()) / n, 3),
            "lands_in_kept_hand": {str(k): round(v / n, 4) for k, v in sorted(kept.items())},
        },
        "by_turn": [dict({k: round(sums[t][k] / n, 2) for k in ("lands", "mana", "spent", "hand", "spells", "damage")},
                         turn=t + 1, every_land_drop=round(on_curve[t] / n, 4)) for t in range(turns)],
        "problems": {
            "land_screw": {"meaning": f"{max(screw_turn - 2, 0)} or fewer lands on turn {screw_turn}",
                           "rate": round(screw / n, 4)},
            "flood": {"meaning": f"more than half the cards drawn by turn {flood_turn} were lands",
                      "rate": round(flood / n, 4)},
            "out_of_plays": {"meaning": f"no spells in hand and 2+ mana unused on turn {flood_turn}",
                             "rate": round(empty / n, 4)},
            "color_screw": {"meaning": "on turns 2-5, had enough mana for a card but not its colors",
                            "rate": round(color_games / n, 4),
                            "colors": {c: round(v / n, 4) for c, v in short_games.most_common()}},
        },
        "commander": {name: {"cast_by_turn": by_turn(c), "median_turn": median(c),
                             "not_cast": round(1 - sum(c.values()) / n, 4)} for name, c in commander.items()},
        "kill": {"life": settings.life, "by_turn": by_turn(kills), "median_turn": median(kills)},
        "cards": {name: {"drawn_per_game": round(d / n, 3), "cast_rate": round(c / d, 4),
                         "average_wait": round(w / d, 2)}
                  for name, (d, c, w) in cards.items()},
        "watched": {name: {k: by_turn(c) for k, c in w.items()} for name, w in watch.items()},
        "margin": round(1.96 * sqrt(0.25 / n), 4),
        "sample_games": logs,
    }


# ----------------------------------------------------------------- the command

ASSUMPTIONS = (
    "Solo play against nobody: no blockers, removal or interaction. Mana, land ramp, fixed card draw, Treasure, "
    "burn, tokens and attacks are simulated; most other text is not. Read trends and comparisons, not exact numbers."
)
BASIC_RATES = (
    ("Any mulligan", lambda r: 1 - r["opening"]["mulligans"].get("0", 0)),
    ("Land screw", lambda r: r["problems"]["land_screw"]["rate"]),
    ("Color screw", lambda r: r["problems"]["color_screw"]["rate"]),
    ("Flood", lambda r: r["problems"]["flood"]["rate"]),
    ("Out of plays", lambda r: r["problems"]["out_of_plays"]["rate"]),
)


def register(sub, common, ctx) -> None:
    """Add the `goldfish` command to mtg.py's parser. ``ctx`` is mtg.py's module (its helpers)."""
    p = sub.add_parser(
        "goldfish", parents=[common], help="Simulate solo games: mulligans, mana, commander turn, clock",
        description="Plays a deck alone over many games and reports opening hands, lands and mana by turn, "
                    "land/color screw, flood, when the commander is cast, slow cards and the goldfish clock.")
    p.add_argument("file", help="Decklist file, '-' for stdin, or a Moxfield/Archidekt URL")
    p.add_argument("--format", help="Deck format (sets life, mulligan and first-draw rules)")
    p.add_argument("--commander", action="append", help="Commander name (if not in the list)")
    p.add_argument("--games", type=int, default=5000, help="Games to play (default 5000)")
    p.add_argument("--turns", type=int, default=10, help="Turns per game (default 10)")
    p.add_argument("--seed", type=int, default=1, help="Same seed, same games (default 1)")
    p.add_argument("--draw", action="store_true", help="Be on the draw instead of on the play")
    p.add_argument("--two-player", action="store_true", help="Commander formats: 1v1, no draw on turn 1 on the play")
    p.add_argument("--life", type=int, help="Opponent's life for the clock (default 20, Commander 40)")
    p.add_argument("--keep", metavar="MIN-MAX", help="Lands in a hand worth keeping (default 2-5, Commander 3-5)")
    p.add_argument("--no-mulligans", action="store_true", help="Keep every opening seven")
    p.add_argument("--card", action="append", help="Also report when this card is drawn, castable and cast (repeatable)")
    p.add_argument("--treat", action="append", metavar="NAME=SPEC",
                   help="Correct how a card is simulated, e.g. 'Rhystic Study=drawturn:1'. SPEC is a comma list of "
                        + gc.OVERRIDE_HELP)
    p.add_argument("--compare", metavar="FILE", help="Second decklist to run under the same settings")
    p.add_argument("--show", type=int, default=0, metavar="N", help="Print the first N games turn by turn")
    p.add_argument("--explain", action="store_true", help="List how every card in the deck was read")
    p.set_defaults(func=lambda conn, args: cmd_goldfish(conn, args, ctx))


def build_deck(conn, ctx, source: str, fmt, commanders, overrides: Dict[str, str]):
    """(SimDeck, decklist.Deck, unknown names) for a decklist, with --treat corrections applied."""
    deck, unknown = ctx.load_deck(conn, source, fmt, commanders)
    models: Dict[str, SimCard] = {}
    for name in deck.counts("main", "commander"):
        card = gc.read_card(name, ctx.card_faces(conn, name))
        if name in overrides:
            try:
                card = gc.apply_override(card, overrides[name])
            except ValueError as e:
                raise ctx.UsageError(f"--treat {name}: {e}")
        models[name] = card
    library = [models[n] for n, q in deck.counts("main").items() for _ in range(q)]
    if len(library) < 7:
        raise ctx.UsageError(f"The main deck in {source} has {len(library)} cards; need at least 7")
    return SimDeck(library, [models[n] for n in deck.counts("commander")]), deck, unknown


def _settings(args, ctx, sim: SimDeck, fmt: Optional[str], watch: Sequence[str]) -> Settings:
    commander_deck = fmt in ctx.COMMANDER_FORMATS if fmt else bool(sim.commanders)
    rules = fmt or ("commander" if commander_deck else "")
    multiplayer = rules in MULTIPLAYER_FORMATS and not args.two_player
    keep = (3, 5) if commander_deck and len(sim.library) > 60 else (2, 5)
    if args.keep:
        low, _, high = args.keep.partition("-")
        if not (low.isdigit() and high.isdigit() and int(low) <= int(high) <= 7):
            raise ctx.UsageError("--keep looks like 2-5")
        keep = (int(low), int(high))
    return Settings(
        games=args.games, turns=args.turns, seed=args.seed, on_draw=args.draw, multiplayer=multiplayer,
        free_mulligan=multiplayer or rules in ("brawl", "standardbrawl"), mulligans=not args.no_mulligans, keep=keep,
        commander_deck=commander_deck, life=args.life or STARTING_LIFE.get(rules, 20),
        commander_damage=rules in COMMANDER_DAMAGE_FORMATS, watch=tuple(watch))


def model_summary(sim: SimDeck) -> dict:
    """How the cards were read, for the reader to check."""
    cards = {c.name: c for c in sim.library + sim.commanders}
    counts = Counter(c.role for c in sim.library)
    return {
        "roles": dict(counts.most_common()),
        "held": sorted(c.name for c in cards.values() if c.role == "held"),
        "never_cast": sorted(c.name for c in cards.values() if c.role == "uncastable"),
        "simplified": {c.name: c.notes for c in sorted(cards.values(), key=lambda c: c.name)
                       if c.notes and c.role not in ("held", "uncastable") and not c.overridden},
        "corrected": sorted(c.name for c in cards.values() if c.overridden),
    }


def parse_treats(conn, ctx, treats) -> Dict[str, str]:
    """{card name: spec} from repeated --treat NAME=SPEC options."""
    overrides = {}
    for raw in treats or ():
        name, eq, spec = raw.rpartition("=")
        if not eq or not name.strip():
            raise ctx.UsageError(f"--treat needs NAME=SPEC, not {raw!r}")
        overrides[ctx.resolve_name(conn, name.strip())] = spec
    return overrides


def cmd_goldfish(conn, args, ctx) -> None:
    if not 1 <= args.turns <= 30 or not 1 <= args.games <= 100000:
        raise ctx.UsageError("--turns must be 1-30 and --games 1-100000")
    if args.compare == "-" and args.file == "-":
        raise ctx.UsageError("Only one decklist can come from stdin")
    overrides = parse_treats(conn, ctx, args.treat)
    watch = [ctx.resolve_name(conn, c) for c in args.card or ()]

    reports, used = [], set()
    for source in [args.file] + ([args.compare] if args.compare else []):
        sim, deck, unknown = build_deck(conn, ctx, source, args.format, args.commander, overrides)
        fmt = ctx.deck_format(args, deck)
        settings = _settings(args, ctx, sim, fmt, watch)
        names = {c.name for c in sim.library + sim.commanders}
        used |= names
        result = simulate(sim, settings, log_games=args.show if not reports else 0)
        result.update(source=source, format=fmt, on_draw=args.draw, multiplayer=settings.multiplayer,
                      keep=list(settings.keep), unknown_cards=unknown, model=model_summary(sim),
                      assumptions=ASSUMPTIONS)
        if args.explain:
            result["cards_read"] = {c.name: describe(c) for c in sim.commanders + sim.library}
        reports.append(result)
    for name in list(overrides) + watch:
        if name not in used:
            raise ctx.UsageError(f"{name} is not in the deck")

    if args.compare:
        rows = compare(*reports)
        ctx.emit(args, {"comparison": rows, "decks": reports}, format_compare(reports, rows))
    else:
        ctx.emit(args, reports[0], format_report(reports[0]))


def _pct(p: float) -> str:
    return f"{p * 100:.0f}%"


def _letters(units: Sequence[int]) -> str:
    return " ".join("any" if u & ANY == ANY else "/".join(c for c in "WUBRGC" if u & BIT[c]) for u in units)


def describe(c: SimCard) -> str:
    """One line on what the simulation thinks a card does."""
    bits = []
    if c.fetchland:
        bits.append("fetches a land")
    if c.mana:
        bits.append(f"taps for {_letters(c.mana)}")
    if c.one_shot:
        bits.append(f"one-shot mana {_letters(c.one_shot)}")
    if c.tapped:
        bits.append("enters tapped" if c.tapped == "always" else "may enter tapped")
    if c.is_creature and c.power:
        bits.append(f"{c.power} power" + (" haste" if c.haste else ""))
    if c.power_x:
        bits.append("X power")
    if c.extra_land_drops:
        bits.append(f"+{c.extra_land_drops} land play(s) each turn")
    for label, eff in (("", c.on_cast), (" each turn", c.each_turn)):
        words = [("draws X" if eff.draw_x else ""), (f"draws {eff.draw}" if eff.draw else ""),
                 (f"discards {eff.discard}" if eff.discard else ""),
                 ("replaces the hand" if eff.new_hand else ""),
                 (f"puts {eff.ramp} land(s) into play" if eff.ramp else ""),
                 (f"finds {eff.land_to_hand} land(s) to hand" if eff.land_to_hand else ""),
                 (f"{eff.treasure} Treasure" if eff.treasure else ""),
                 (f"adds {_letters(eff.ritual)}" if eff.ritual else ""),
                 (f"+{eff.land_drops} land play(s)" if eff.land_drops else ""),
                 (f"{eff.damage} damage" if eff.damage else ""),
                 (f"{eff.tokens} power of tokens" if eff.tokens else "")]
        bits += [w + label for w in words if w]
    text = ", ".join(bits) or ("held, never cast" if c.held else "no effect")
    return f"{c.role}: {text}" + (f" [{'; '.join(c.notes)}]" if c.notes and not c.overridden else "") \
        + (" [corrected with --treat]" if c.overridden else "")


def slow_cards(r: dict, limit: int = 6) -> List[Tuple[str, dict]]:
    """Cards that sat in hand longest, leaving out those the simulation never casts."""
    skip = set(r["model"]["held"]) | set(r["model"]["never_cast"])
    rows = [(n, c) for n, c in r["cards"].items() if n not in skip and c["average_wait"] >= 1.5]
    return sorted(rows, key=lambda x: -x[1]["average_wait"])[:limit]


def format_report(r: dict) -> str:
    opening, problems, model = r["opening"], r["problems"], r["model"]
    seat = "first player draws on turn 1" if r["multiplayer"] else ("on the draw" if r["on_draw"] else "on the play")
    lines = [f"Goldfished {r['games']} games, {r['turns']} turns each, {seat} (seed {r['seed']}). "
             f"Percentages are within about {r['margin'] * 100:.1f} points.",
             f"Library: {r['deck_size']} cards. " + ", ".join(f"{k} {v}" for k, v in model["roles"].items()), "",
             "Opening hands: kept seven without a mulligan "
             f"{_pct(opening['mulligans'].get('0', 0))}, average mulligans {opening['average_mulligans']:.2f} "
             f"(keeps {r['keep'][0]}-{r['keep'][1]} lands)",
             "  Lands in the kept hand: " + "  ".join(f"{k}:{_pct(v)}" for k, v in opening["lands_in_kept_hand"].items()),
             ""]
    commanders = list(r["commander"].items())
    head = "Turn  Lands  Mana  Spent  Hand  All land drops"
    for name, _ in commanders:
        head += f"  {name.split(',')[0].split(' // ')[0][:16]} cast"
    lines.append(head + "  Damage  Won")
    for i, row in enumerate(r["by_turn"]):
        line = (f"{row['turn']:>4}  {row['lands']:>5.1f}  {row['mana']:>4.1f}  {row['spent']:>5.1f}  {row['hand']:>4.1f}"
                f"  {_pct(row['every_land_drop']):>14}")
        for name, c in commanders:
            width = len(name.split(",")[0].split(" // ")[0][:16]) + 5
            line += f"  {_pct(c['cast_by_turn'][i]):>{width}}"
        lines.append(line + f"  {row['damage']:>6.1f}  {_pct(r['kill']['by_turn'][i]):>3}")
    lines += ["  (averages; Lands, Mana and Hand at end of turn; cast and Won are \"by this turn\")", ""]
    for name, c in commanders:
        lines.append(f"Commander {name}: " + (f"usually down by turn {c['median_turn']}" if c["median_turn"]
                     else "cast in under half the games") + f", not cast by turn {r['turns']} in {_pct(c['not_cast'])}")
    for label, key in (("Land screw", "land_screw"), ("Color screw", "color_screw"), ("Flood", "flood"),
                       ("Out of plays", "out_of_plays")):
        p = problems[key]
        extra = ", ".join(f"{c} {_pct(v)}" for c, v in p.get("colors", {}).items())
        lines.append(f"{label}: {_pct(p['rate'])} of games ({p['meaning']}{'; short on ' + extra if extra else ''})")
    kill = r["kill"]
    lines.append(f"Clock: {kill['life']} damage " + (f"by turn {kill['median_turn']} in half the games"
                 if kill["median_turn"] else f"in {_pct(kill['by_turn'][-1])} of games by turn {r['turns']}")
                 + " with no blockers")
    slow = slow_cards(r)
    if slow:
        lines.append("Longest in hand: " + "; ".join(
            f"{n} ({c['average_wait']:.1f} turns, cast {_pct(c['cast_rate'])} of the time drawn)" for n, c in slow))
    for name, w in r["watched"].items():
        lines.append(f"{name}, by turn:")
        for key in ("drawn", "castable", "cast"):
            lines.append(f"  {key:<8} " + "  ".join(f"T{i} {_pct(p)}" for i, p in enumerate(w[key], 1)))
        lines.append("  (castable: drawn and affordable at the start of the main phase)")
    lines.append("")
    if model["held"]:
        lines.append(f"Held, never cast (nothing to do in a solo game): {', '.join(model['held'])}")
    if model["never_cast"]:
        lines.append(f"Never cast: {', '.join(model['never_cast'])}")
    if model["corrected"]:
        lines.append(f"Corrected with --treat: {', '.join(model['corrected'])}")
    if model["simplified"]:
        groups: Dict[str, List[str]] = defaultdict(list)
        for name, notes in model["simplified"].items():
            for note in notes:
                groups[note].append(name)
        lines.append("Simplified cards (correct important ones with --treat):")
        lines += [f"  {note}: {', '.join(names)}" for note, names in groups.items()]
    if r["unknown_cards"]:
        lines.append("Unrecognized cards (kept in the deck as blanks):")
        lines += [f"  {u}" for u in r["unknown_cards"]]
    if "cards_read" in r:
        lines += ["", "How each card was read:"] + [f"  {n}: {d}" for n, d in r["cards_read"].items()]
    for i, log in enumerate(r["sample_games"], 1):
        lines += ["", f"--- Game {i} ---"] + log
    lines += ["", "Assumptions: " + ASSUMPTIONS]
    return "\n".join(lines)


def compare(a: dict, b: dict) -> List[dict]:
    """Side-by-side rates. `clear` marks differences larger than the simulation noise."""
    rows = []

    def rate(label: str, x: float, y: float) -> None:
        noise = 1.96 * sqrt((x * (1 - x) + y * (1 - y)) / a["games"])
        rows.append({"what": label, "a": round(x, 4), "b": round(y, 4), "unit": "rate",
                     "clear": abs(x - y) > noise})

    for label, get in BASIC_RATES:
        rate(label, get(a), get(b))
    marks = sorted({t for t in (3, 4, 5, 6, 8) if t <= a["turns"]})
    for t in marks:
        rate(f"All land drops through turn {t}", a["by_turn"][t - 1]["every_land_drop"], b["by_turn"][t - 1]["every_land_drop"])
    for name in a["commander"]:
        if name in b["commander"]:
            for t in marks:
                rate(f"{name} cast by turn {t}", a["commander"][name]["cast_by_turn"][t - 1],
                     b["commander"][name]["cast_by_turn"][t - 1])
    for t in sorted({t for t in (4, 5, 6, 8, a["turns"]) if t <= a["turns"]}):
        rate(f"Won by turn {t}", a["kill"]["by_turn"][t - 1], b["kill"]["by_turn"][t - 1])
    for t in sorted({min(5, a["turns"]), a["turns"]}):
        rows.append({"what": f"Mana spent through turn {t}", "unit": "average",
                     "a": round(sum(r["spent"] for r in a["by_turn"][:t]), 2),
                     "b": round(sum(r["spent"] for r in b["by_turn"][:t]), 2), "clear": None})
    return rows


def format_compare(reports: Sequence[dict], rows: Sequence[dict]) -> str:
    a, b = reports
    lines = [f"Goldfished {a['games']} games of each deck, {a['turns']} turns.",
             f"A: {a['source']} ({a['deck_size']} cards, {a['lands_in_deck']} lands)",
             f"B: {b['source']} ({b['deck_size']} cards, {b['lands_in_deck']} lands)", ""]
    width = max(len(r["what"]) for r in rows)
    lines.append(f"{'':<{width}}  {'A':>6}  {'B':>6}  Change")
    for r in rows:
        if r["unit"] == "rate":
            change = f"{(r['b'] - r['a']) * 100:+.1f} points" + ("" if r["clear"] else " (within noise)")
            lines.append(f"{r['what']:<{width}}  {r['a'] * 100:>5.1f}%  {r['b'] * 100:>5.1f}%  {change}")
        else:
            lines.append(f"{r['what']:<{width}}  {r['a']:>6.1f}  {r['b']:>6.1f}  {r['b'] - r['a']:+.1f}")
    for label, r in (("A", a), ("B", b)):
        if r["unknown_cards"]:
            lines.append(f"Unrecognized cards in {label} (kept as blanks): " + "; ".join(r["unknown_cards"]))
    for i, log in enumerate(a["sample_games"], 1):
        lines += ["", f"--- Deck A, game {i} ---"] + log
    lines += ["", "Run each list on its own to see how its cards were read.", "Assumptions: " + ASSUMPTIONS]
    return "\n".join(lines)
