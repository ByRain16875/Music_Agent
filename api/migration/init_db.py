"""Apply the numbered PostgreSQL scripts only. Never execute tests or reset data."""
if __package__:
    from .common import API, cli
else:
    from common import API, cli


def initialize(db):
    for path in sorted((API / "sql").glob("[0-9][0-9][0-9]_*.sql")):
        try:
            db.execute(path.read_text(encoding="utf-8-sig"))
        except Exception:
            db.rollback()
            print("建表失败", path.name)
            raise
        print("已执行", path.name)


if __name__ == "__main__":
    cli(initialize)
