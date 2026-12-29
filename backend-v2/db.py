"""Versioned local store. Use one short transaction per operation."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PATH = Path(os.getenv("QI_DB", ROOT / "data/v2/home.sqlite3"))


def ident():
    return uuid4().hex


class Store(sqlite3.Connection):
    def one(self, sql, *args):
        row = self.execute(sql, args).fetchone()
        return dict(row) if row else None

    def rows(self, sql, *args):
        return [dict(r) for r in self.execute(sql, args)]


@contextmanager
def transaction(write=True):
    db = sqlite3.connect(PATH, timeout=5, factory=Store)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


def migrate():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with transaction() as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        files = sorted(Path(__file__).with_name("migrations").glob("*.sql"))
        if version > len(files):
            raise RuntimeError("数据库比本程序更新")
        # Phase 5 and the keeper branch independently shipped versions 6–8.
        # Replay keeper migrations only for the demo registry lineage.
        if 6 <= version <= 8 and db.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='demo_homes'"):
            version = 5
        for number, file in enumerate(files, 1):
            assert int(file.stem) == number
            if number > version:
                # Keep DDL and version changes in the same transaction.
                statement = ""
                for line in file.read_text(encoding="utf-8").splitlines(True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        db.execute(statement)
                        statement = ""
                if statement.strip():
                    raise ValueError(file)
                db.execute(f"PRAGMA user_version={number}")
