"""The wizard's questions and answers on a terminal: plain lines, so it works over ssh and with answers piped in."""
from __future__ import annotations

import getpass

YES = {"y", "yes", "예", "네", "ㅇ"}
NO = {"n", "no", "아니오", "아니요", "ㄴ"}


class Terminal:
    def __init__(self, words, read=input, read_secret=getpass.getpass, write=print):
        self.words, self._read, self._read_secret, self.write = words, read, read_secret, write

    def say(self, key: str = "", **fill) -> None:
        self.write(self.words.lines(key, **fill) if key else "")

    def ask(self, key: str, default: str = "", **fill) -> str:
        """A line of text. An empty answer is the default; `-` is an empty answer where there is a default."""
        answer = self._read(self.words(key, **fill) + (f" [{default}]" if default else "") + ": ").strip()
        if answer == "-":
            return ""
        return answer or default

    def yes(self, key: str, default: bool = True, **fill) -> bool:
        while True:
            answer = self._read(f"{self.words(key, **fill)} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
            if not answer:
                return default
            if answer in YES | NO:
                return answer in YES
            self.say("terminal.yes_or_no")

    def _numbered(self, key: str, options: list[tuple[str, str]], fill: dict) -> None:
        self.write(self.words(key, **fill))
        for number, (_, label) in enumerate(options, 1):
            self.write(f"  {number}) {label}")

    def choose(self, key: str, options: list[tuple[str, str]], default: str = "", **fill) -> str:
        """One of the options, each an (id, label): answered by its number."""
        self._numbered(key, options, fill)
        ids = [option for option, _ in options]
        shown = str(ids.index(default) + 1) if default in ids else ""
        while True:
            answer = self._read(self.words("terminal.number") + (f" [{shown}]" if shown else "") + ": ").strip() or shown
            if answer.isdigit() and 1 <= int(answer) <= len(ids):
                return ids[int(answer) - 1]
            self.say("terminal.one_number", most=len(ids))

    def choose_many(self, key: str, options: list[tuple[str, str]], default: list[str], **fill) -> list[str]:
        """One or more of the options: answered by their numbers, with commas between them."""
        self._numbered(key, options, fill)
        ids = [option for option, _ in options]
        shown = ",".join(str(ids.index(option) + 1) for option in default if option in ids)
        while True:
            answer = self._read(self.words("terminal.numbers") + (f" [{shown}]" if shown else "") + ": ").strip() or shown
            picked = [part.strip() for part in answer.replace(" ", ",").split(",") if part.strip()]
            if picked and all(part.isdigit() and 1 <= int(part) <= len(ids) for part in picked):
                numbers = {int(part) for part in picked}      # as numbers: 01 is the first option too
                return [option for number, option in enumerate(ids, 1) if number in numbers]
            self.say("terminal.some_numbers", most=len(ids))

    def secret(self, key: str, **fill) -> str:
        """A line that is not shown as it is typed."""
        return self._read_secret(self.words(key, **fill) + ": ")
