"""Список дел из tasks.md: его показывает страница «Работа».

- [ ] дело            ещё не сделано
- [x] дело            сделано
# Заголовок          название списка (необязательно)
Строка без квадратных скобок, но с «-» тоже считается делом.
"""
import os
import re
from pathlib import Path

from i18n import Raw

ITEM = re.compile(r"^(\s*[-*]\s+)(?:\[([ xXхХ])\]\s*)?(.+?)\s*$")


class Tasks:
    def __init__(self, path):
        self.path = Path(path)
        self._open = None              # невыполненные дела при прошлом чтении

    def _lines(self):
        try:
            return self.path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeDecodeError):
            return None

    @staticmethod
    def parse(lines):
        title, items = None, []
        for n, line in enumerate(lines):
            if line.startswith("#"):
                title = title or line.lstrip("#").strip()
                continue
            m = ITEM.match(line)
            if m:
                items.append({"text": Raw(m.group(3)), "done": (m.group(2) or " ") != " ", "line": n})
        return {"title": Raw(title) if title else None, "items": items}

    def read(self):
        """Список дел и то, что закрыли с прошлого чтения; None, если файла нет."""
        lines = self._lines()
        if lines is None:
            self._open = None
            return None
        data = self.parse(lines)
        done = {i["text"] for i in data["items"] if i["done"]}
        data["closed"] = [t for t in self._open or () if t in done]
        self._open = [i["text"] for i in data["items"] if not i["done"]]
        return data

    def complete(self):
        """Отмечает первое невыполненное дело. Возвращает его текст или None."""
        lines = self._lines()
        if lines is None:
            return None
        item = next((i for i in self.parse(lines)["items"] if not i["done"]), None)
        if item is None:
            return None
        lines[item["line"]] = ITEM.sub(lambda m: f"{m.group(1)}[x] {m.group(3)}", lines[item["line"]])
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as e:                   # файл занят редактором
            print("список дел:", e)
            return None
        return item["text"]
