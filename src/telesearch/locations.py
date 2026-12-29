"""Compare place names the way people write them.

"Sek 7, Shah Alam", "seksyen 7 shah alam" and "Shah Alam Section 7" are the
same place. "Seksyen 17" and "Seksyen 70" are not.
"""

import itertools
import re
import unicodedata

# canonical name : other spellings (one word each) ; next canonical name ...
DEFAULT_ALIASES = (
    "seksyen:section,sek,sec,sect;presint:precinct;jalan:jln;lorong:lrg;persiaran:psrn;"
    "taman:tmn;bandar:bdr;kampung:kampong,kg,kpg;bukit:bkt;sungai:sg,sungei;seri:sri;"
    "shah alam:shahalam;petaling jaya:pj;kuala lumpur:kl"
)
MAX_SPELLINGS = 8

# These words only start a name, so the word after them belongs to it:
# "Setia Alam" is not in "Setia Indah, Shah Alam".
NAME_STARTS = {
    "seksyen", "presint", "jalan", "lorong", "persiaran", "taman", "bandar",
    "kampung", "bukit", "sungai", "kota", "kuala", "seri", "setia",
}  # fmt: skip

# Other places with a name of two words. Without them, "Damansara Jaya" would
# also find "Damansara Damai, Petaling Jaya".
TOWNS = {
    ("shah", "alam"), ("petaling", "jaya"), ("subang", "jaya"), ("kelana", "jaya"),
    ("damansara", "jaya"), ("damansara", "damai"), ("damansara", "utama"),
    ("damansara", "perdana"), ("damansara", "heights"), ("ara", "damansara"),
    ("mutiara", "damansara"), ("puncak", "alam"), ("alam", "impian"),
    ("mont", "kiara"), ("batu", "caves"), ("putra", "heights"), ("johor", "bahru"),
}  # fmt: skip

# A number after one of these words is not part of a place name, as in
# "teres 2 tingkat" or "RM500".
HOME_WORDS = {
    "rumah", "house", "teres", "teras", "terrace", "condo", "kondo", "condominium", "kondominium",
    "apartment", "apartmen", "pangsapuri", "flat", "banglo", "bungalow", "townhouse", "studio",
    "bilik", "room", "unit", "rm",
}  # fmt: skip

INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u2060\ufe0e\ufe0f\ufeff]")
DASHES = re.compile(r"[\u2010-\u2015\u2212]")


def simplify(text: str) -> str:
    """Lower case, with plain letters, digits and dashes. Ads often use styled ones."""
    text = unicodedata.normalize("NFKC", INVISIBLE.sub("", text))
    return DASHES.sub("-", text).lower()


def split_words(text: str) -> list[str]:
    """Words and numbers, so "Sek.7/U12" becomes ["sek", "7", "u", "12"]."""
    return re.findall(r"[^\W\d_]+|\d+", simplify(text))


class Places:
    def __init__(self, aliases: str = DEFAULT_ALIASES):
        # canonical words -> every spelling, the canonical one first
        self.spellings: dict[tuple[str, ...], list[str]] = {}
        # one alias word -> its canonical words
        self.canonical: dict[str, tuple[str, ...]] = {}
        for group in aliases.split(";"):
            name, _, others = group.partition(":")
            words = tuple(split_words(name))
            spellings = [word for other in others.split(",") for word in split_words(other)]
            if words and spellings:
                self.spellings[words] = [" ".join(words), *spellings]
                self.canonical.update(dict.fromkeys(spellings, words))

    def words(self, text: str) -> list[str]:
        """The words of a place name with every alias replaced by its main name."""
        return [word for raw in split_words(text) for word in self.canonical.get(raw, (raw,))]

    def parts(self, query: str) -> list[list[str]]:
        """Split a query into names whose words must stay side by side.

        A number belongs to the place before it, so "Shah Alam Sek 7" becomes
        [["shah", "alam"], ["seksyen", "7"]]. Words that are not known to
        belong together become one part each.
        """
        words = self.words(query)
        parts: list[list[str]] = []
        while words:
            if tuple(words[:2]) in TOWNS:
                parts.append(words[:2])
                words = words[2:]
                continue
            word = words.pop(0)
            before = parts[-1][-1] if parts else ""
            if before in NAME_STARTS or (before and word.isdigit() and before not in HOME_WORDS):
                parts[-1].append(word)
            else:
                parts.append([word])
        return parts

    def matches(self, query: str, text: str) -> bool:
        """True if every part of the query is in the text, in any order."""
        parts = self.parts(query)
        words = self.words(text)
        return bool(parts) and all(_contains(words, part) for part in parts)

    def in_place(self, query: str, text: str, locations: list[str]) -> list[bool]:
        """Say for each listing of one post if it is in the searched place.

        `text` is the post and `locations` has the location of each listing.
        Words that no location mentions, such as "teres" or a university
        nearby, may come from the post text. A part with a number may not: a
        home in Seksyen 13 can be "5 minutes from Seksyen 7". If the AI gave no
        location, the post text is all there is to go by.
        """
        parts = self.parts(query)
        post = self.words(text)
        found = [bool(parts)] * len(locations)
        places = [self.words(location) or post for location in locations]
        for part in parts:
            here = [_contains(words, part) for words in places]
            numbered = len(part) > 1 and part[-1].isdigit()
            if any(here) or numbered:
                found = [before and now for before, now in zip(found, here)]
            elif not _contains(post, part):
                return [False] * len(locations)
        return found

    def search_terms(self, query: str) -> list[str]:
        """The spellings worth searching for, because Telegram knows no aliases."""
        words = self.words(query)
        choices: list[list[str]] = []
        position = 0
        while position < len(words):
            for name, spellings in self.spellings.items():
                if tuple(words[position : position + len(name)]) == name:
                    choices.append(spellings)
                    position += len(name)
                    break
            else:
                choices.append([words[position]])
                position += 1
        combined = (" ".join(choice) for choice in itertools.product(*choices))
        # sorted() is stable, so spellings with the fewest aliases come first.
        ranked = sorted(combined, key=lambda term: sum(word in self.canonical for word in term.split()))
        return ranked[:MAX_SPELLINGS]


def _contains(words: list[str], part: list[str]) -> bool:
    size = len(part)
    return any(words[i : i + size] == part for i in range(len(words) - size + 1))
