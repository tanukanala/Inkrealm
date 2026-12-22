import random

CHARACTER_FIRST = {
    "fantasy": ["Maren", "Corin", "Tamsin", "Aldric", "Sorrel", "Bram", "Vesper"],
    "whimsy": ["Pippa", "Oriole", "Fern", "Clover", "Milo", "Hazel", "Wren"],
    "pressroom": ["Arthur", "Clara", "Julian", "Nora", "Felix", "Maeve", "Owen"],
}
CHARACTER_LAST = {
    "fantasy": ["Ashford", "Vane", "Blackwood", "Cairn", "Dusk", "Thorne", "Mercer"],
    "whimsy": ["Tealeaf", "Moonbrook", "Bramble", "Dewdrop", "Pebble", "Fable", " Finch"],
    "pressroom": ["Sterling", "Hollis", "Alder", "Bennett", "Kerr", "Sutton", "Ware"],
}

PLACE_PREFIX = {
    "fantasy": ["Iron", "Glass", "Cinder", "Gloom", "Sunken", "Ash", "High"],
    "whimsy": ["Lantern", "Dew", "Moss", "Velvet", "Starling", "Honey", "Cloud"],
    "pressroom": ["Old", "North", "Harbor", "Station", "Mercer", " Foundry", "West"],
}
PLACE_SUFFIX = {
    "fantasy": ["spire", "reach", "hold", "maw", "keep", "fen", "crest"],
    "whimsy": ["hollow", "meadow", "wick", "glade", "cott", "brook", "vale"],
    "pressroom": ["quay", "row", "square", "press", "lane", "wharf", "yard"],
}


def generate_names(kind: str = "character", vibe: str = "fantasy", count: int = 5) -> list[str]:
    vibe_key = vibe if vibe in CHARACTER_FIRST else "fantasy"
    count = max(1, min(count, 12))
    results: list[str] = []

    for _ in range(count):
        if kind == "place":
            prefix = random.choice(PLACE_PREFIX[vibe_key]).strip()
            suffix = random.choice(PLACE_SUFFIX[vibe_key]).strip()
            results.append(f"{prefix}{suffix}" if random.random() < 0.35 else f"{prefix} {suffix}")
        else:
            first = random.choice(CHARACTER_FIRST[vibe_key]).strip()
            last = random.choice(CHARACTER_LAST[vibe_key]).strip()
            results.append(f"{first} {last}")

    return results