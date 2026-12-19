import os

import uvicorn


def main() -> None:
    port = int(os.environ.get("PORT", "43123"))
    uvicorn.run("guardsuite.app:app", host="0.0.0.0", port=port, log_level="info")


if __name__ == "__main__":
    main()
