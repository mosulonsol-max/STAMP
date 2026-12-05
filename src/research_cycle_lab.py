"""Run the laboratory on the diagnosis produced by the monitoring cycle."""
import json

import autonomous_lab
import experiment_evaluator
import experiment_generator
import sandbox_governor


def run(root=autonomous_lab.ROOT):
    audit = autonomous_lab.run(root)
    proposals = experiment_generator.generate(root, lab=audit)
    output = root / "data" / "lab_experiments.json"
    output.write_text(json.dumps(proposals, indent=2) + "\n")
    evaluation = experiment_evaluator.run(root, limit=4)
    decisions = sandbox_governor.run(root)
    return {"audit": audit["flow"]["state"], "proposals": len(proposals["experiments"]),
            "evaluated": evaluation["evaluated"], "decisions": len(decisions["decisions"])}


if __name__ == "__main__":
    print(json.dumps(run()))
