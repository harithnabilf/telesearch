"""Compare place names the way people write them.

"Sek 7, Shah Alam", "seksyen 7 shah alam" and "Shah Alam Section 7" are the
same place. "Seksyen 17" and "Seksyen 70" are not.
"""

import itertools
import re
import unicodedata

# canonical name : other spellings (one word each) ; next canonical name ...
DEFAULT_ALIASES = (
    "seksyen:section,sek,sec,sect;jalan:jln;taman:tmn;bandar:bdr;"
    "kampung:kampong,kg,kpg;shah alam:shahalam"
)
MAX_SPELLINGS = 8


def simplify(text: str) -> str:
    """Lower case, and turn styled Unicode letters (common in ads) into plain ones."""
    return unicodedata.normalize("NFKC", text).lower()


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

    def matches(self, query: str, text: str) -> bool:
        """True if every part of the query is in the text, in any order.

        A number belongs to the word before it, so "seksyen 7" only matches
        those two words side by side.
        """
        parts = _parts(self.words(query))
        words = self.words(text)
        return bool(parts) and all(_contains(words, part) for part in parts)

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


def _parts(words: list[str]) -> list[list[str]]:
    """Group each word with the numbers that follow it."""
    parts: list[list[str]] = []
    for word in words:
        if word.isdigit() and parts:
            parts[-1].append(word)
        else:
            parts.append([word])
    return parts


def _contains(words: list[str], part: list[str]) -> bool:
    size = len(part)
    return any(words[i : i + size] == part for i in range(len(words) - size + 1))
