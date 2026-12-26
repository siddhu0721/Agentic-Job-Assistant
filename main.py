from pathlib import Path

from profile_store import load_profile
from workflow import analyze_application


def main():

    profile = load_profile("data/profile.json")

    jd = Path("data/job_description.txt").read_text(
        encoding="utf-8"
    )

    mode = input("Analysis mode (basic/hybrid): ").strip()

    result = analyze_application(
        profile,
        jd,
        mode=mode
    )

    print(result.model_dump_json(indent=4))


if __name__ == "__main__":

    try:
        main()

    except Exception as e:
        print(f"Application error: {e}")