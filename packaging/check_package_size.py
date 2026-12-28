"""Keep the standard app, including its bundled characters, within the release budget."""
from pathlib import Path
import sys

LIMIT = 200_000_000


def check_size(path):
    size = Path(path).stat().st_size
    print(f"{Path(path).name} · {size / 1_000_000:.2f} MB")
    if size > LIMIT:
        raise SystemExit("主安装包超过 200 MB。请检查是否误打包了分析环境、模型或额外角色资源。")


if __name__ == "__main__":
    check_size(sys.argv[1])
