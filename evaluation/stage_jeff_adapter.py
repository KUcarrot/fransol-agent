"""Stage the FranSOL LoRA files in the format expected by Jeff v1.2."""

import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from intent_classifier import QUESTION


DESTINATION = Path(__file__).resolve().parents[1] / "output" / "jeff-adapters" / "fransol-six"


def stage(source: Path) -> None:
    config = json.loads((source / "decision_config.json").read_text(encoding="utf-8"))
    labels = list(QUESTION["criteria"])
    if config.get("heldout_labels") != labels:
        raise ValueError("프랜솔 6개 의도용 어댑터인지 확인해 주세요.")
    config["max_options"] = len(labels)
    if DESTINATION.exists():
        raise FileExistsError(DESTINATION)

    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DESTINATION.parent.parent) as temp:
        adapter = Path(temp) / DESTINATION.name
        adapter.mkdir()
        for name in ("adapter_config.json", "adapter_model.safetensors", "readout.safetensors"):
            shutil.copy2(source / name, adapter / name)
        (adapter / "decision_config.json").write_text(
            json.dumps(config, indent=2) + "\n", encoding="utf-8",
        )
        adapter.rename(DESTINATION)
    print(DESTINATION)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="프랜솔 LoRA 학습 결과 폴더")
    stage(parser.parse_args().source)
