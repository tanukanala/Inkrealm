import random

FIRST_BY_GENDER = {
    "female": ["Maren", "Clara", "Tamsin", "Nora", "Sorrel", "Aurelia", "Freya", "Yuki", "Amara", "Zara", "Sora", "Leila", "Elena", "Pippa", "Ivy", "Maeve"],
    "male": ["Corin", "Aldric", "Bram", "Julian", "Felix", "Orion", "Kenji", "Tariq", "Mateo", "Rowan", "Arthur", "Soren", "Darius", "Gideon", "Ezra", "Milo"],
    "neutral": ["Vesper", "Wren", "Sage", "Arden", "Linden", "Cael", "Quinn", "Sol", "Avery", "Ember", "Shay", "Noa", "River", "Ash", "Kestrel", "Blair"],
}

SPECIES_FLAVOR = {
    "human": {
        "first": ["Elena", "Marcus", "Hannah", "Lucas", "Nadia", "Omar", "Mei", "Tomas"],
        "last": ["Ashford", "Mercer", "Hollis", "Sterling", "Bennett", "Kerr", "Sutton", "Ware"],
    },
    "elf": {
        "first": ["Aelindra", "Theren", "Saelor", "Lirien", "Faelan", "Sylvar", "Elaria", "Caelith"],
        "last": ["Silverleaf", "Moonwhisper", "Dawnstrider", "Starbloom", "Windmere", "Nightbreeze"],
    },
    "dwarf": {
        "first": ["Bram", "Thora", "Dori", "Hilda", "Krag", "Orin", "Bryn", "Tordek"],
        "last": ["Ironforge", "Stonehelm", "Deepdelve", "Coppervein", "Anvilcrest", "Flintbeard"],
    },
    "fae": {
        "first": ["Pippa", "Oriole", "Fern", "Clover", "Thistle", "Gossamer", "Lark", "Moth"],
        "last": ["Moonbrook", "Dewdrop", "Bramble", "Tealeaf", "Frostwing", "Starling"],
    },
    "demon": {
        "first": ["Azarel", "Vex", "Malakor", "Nyx", "Lilith", "Zeph", "Ignis", "Raze"],
        "last": ["Cindervane", "Duskfall", "Ashborne", "Nightveil", "Obsidian", "Thorne"],
    },
    "dragonkin": {
        "first": ["Ignar", "Syra", "Draven", "Kaida", "Vael", "Pyra", "Orthus", "Zara"],
        "last": ["Flamecrest", "Skyrender", "Scalebound", "Emberwing", "Stormscale"],
    },
}

NATIONALITY_LAST = {
    "any": [],
    "nordic": ["Lindqvist", "Solberg", "Eklund", "Bjornson", "Halvorsen", "Strand"],
    "celtic": ["Gallagher", "O'Sullivan", "Byrne", "MacLeod", "Kavanagh", "Reid"],
    "mediterranean": ["Conti", "Ferrara", "Rossi", "Moretti", "Vargas", "Costa"],
    "east_asian": ["Sato", "Tanaka", "Lin", "Chen", "Park", "Fujimoto"],
    "middle_eastern": ["Haddad", "Mansour", "Farah", "Nassar", "Khoury", "Zaid"],
    "fantasy_imperial": ["Vane", "Blackwood", "Cairn", "Ravenscroft", "Valerius", "Thorne"],
}

RELIGION_MIDDLE_OR_SURNAME = {
    "any": [],
    "christian": ["Grace", "Gabriel", "Faith", "Michael", "Paul", "Thomas", "Mercy"],
    "islamic": ["Noor", "Amir", "Karim", "Zain", "Malik", "Yasmin", "Tariq"],
    "hindu": ["Dev", "Arya", "Kiran", "Meera", "Rohan", "Ananya", "Veda"],
    "buddhist": ["Bodhi", "Tenzin", "Lotus", "Dharma", "Ren", "Kai"],
    "jewish": ["Shira", "Avi", "Miriam", "Asher", "Talia", "Levi"],
    "pagan_mythic": ["Solstice", "Omen", "Rune", "Wisp", "Vesper", "Briar", "Hearth"],
    "secular": ["Alder", "Rowan", "Linden", "Claire", "James", "Lee"],
}

PLACE_PREFIX = {
    "fantasy": ["Iron", "Glass", "Cinder", "Gloom", "Sunken", "Ash", "High", "Silver", "Frost", "Ember"],
    "whimsy": ["Lantern", "Dew", "Moss", "Velvet", "Starling", "Honey", "Cloud", "Willow", "Clover", "Petal"],
    "pressroom": ["Old", "North", "Harbor", "Station", "Mercer", "Foundry", "West", "Beacon", "Bridge", "Crown"],
    "coastal": ["Salt", "Tide", "Drift", "Coral", "Storm", "Fog", "Pearl", "Anchor"],
    "mountain": ["Crag", "Peak", "Stone", "Pine", "Slate", "Summit", "Eagle", "Ridge"],
}

PLACE_SUFFIX = {
    "city": ["haven", "hold", "port", "burgh", "gate", "shire", "ford", "ton"],
    "village": ["wick", "brook", "vale", "ham", "hollow", "meadow", "cross", "mill"],
    "region": ["reach", "march", "expanse", "basin", "highlands", "wilds", "downs"],
    "landmark": ["spire", "keep", "quay", "tower", "arch", "falls", "citadel", "monolith"],
}


def _matches_affixes(word: str, starts_with: str, ends_with: str) -> bool:
    w = word.lower()
    if starts_with and not w.startswith(starts_with.lower()):
        return False
    if ends_with and not w.endswith(ends_with.lower()):
        return False
    return True


def generate_character_names(
    gender: str = "any",
    species: str = "human",
    nationality: str = "any",
    religion: str = "any",
    starts_with: str = "",
    ends_with: str = "",
    include_middle: bool = False,
    count: int = 6,
) -> list[str]:
    count = max(1, min(count, 16))
    sw = starts_with.strip()
    ew = ends_with.strip()

    first_pool = list(SPECIES_FLAVOR.get(species, SPECIES_FLAVOR["human"])["first"])
    if gender in FIRST_BY_GENDER:
        first_pool = FIRST_BY_GENDER[gender] + first_pool
    else:
        first_pool = FIRST_BY_GENDER["female"] + FIRST_BY_GENDER["male"] + FIRST_BY_GENDER["neutral"] + first_pool

    last_pool = list(SPECIES_FLAVOR.get(species, SPECIES_FLAVOR["human"])["last"])
    if nationality in NATIONALITY_LAST and NATIONALITY_LAST[nationality]:
        last_pool = NATIONALITY_LAST[nationality] + last_pool

    middle_pool = RELIGION_MIDDLE_OR_SURNAME.get(religion, []) or first_pool

    results: list[str] = []
    attempts = 0
    while len(results) < count and attempts < 200:
        attempts += 1
        first = random.choice(first_pool)
        last = random.choice(last_pool)
        if sw and not first.lower().startswith(sw.lower()):
            if attempts > 40:
                first = sw.capitalize() + first[len(sw):].lower()
            else:
                continue
        if ew and not last.lower().endswith(ew.lower()):
            if attempts > 40:
                last = last + ew.lower()
            else:
                continue
        if include_middle:
            mid = random.choice(middle_pool)
            name = f"{first} {mid} {last}"
        else:
            name = f"{first} {last}"
        if name not in results:
            results.append(name)

    return results


def generate_place_names(
    vibe: str = "fantasy",
    place_type: str = "city",
    starts_with: str = "",
    ends_with: str = "",
    count: int = 6,
) -> list[str]:
    count = max(1, min(count, 16))
    sw = starts_with.strip()
    ew = ends_with.strip()

    prefixes = PLACE_PREFIX.get(vibe, PLACE_PREFIX["fantasy"])
    suffixes = PLACE_SUFFIX.get(place_type, PLACE_SUFFIX["city"])

    results: list[str] = []
    attempts = 0
    while len(results) < count and attempts < 200:
        attempts += 1
        p = random.choice(prefixes)
        s = random.choice(suffixes)
        candidate = f"{p}{s}" if random.random() < 0.45 else f"{p} {s.capitalize()}"
        if not _matches_affixes(candidate, sw, ew):
            if attempts > 50:
                if sw and not candidate.lower().startswith(sw.lower()):
                    candidate = sw.capitalize() + candidate.lower()
                if ew and not candidate.lower().endswith(ew.lower()):
                    candidate = candidate + ew.lower()
            else:
                continue
        if candidate not in results:
            results.append(candidate)

    return results


def generate_names(kind: str = "character", vibe: str = "fantasy", count: int = 5) -> list[str]:
    if kind == "place":
        return generate_place_names(vibe=vibe, count=count)
    return generate_character_names(count=count)