"""Lance chaque configuration sur plusieurs graines et affiche moyenne ± écart-type.

Lancement :  env\\Scripts\\python.exe experiments.py
"""

import statistics

from taxi_model import TaxiModel

SEEDS = range(10)
STEPS = 500

# (nom, réglages) : chaque ligne du tableau du rapport
CONFIGS = [
    ("1 place", dict(capacity=1)),
    ("2 places, sans détour", dict(capacity=2)),
    ("2 places, détours", dict(capacity=2, allow_route_change=True)),
    ("4 places, détours", dict(capacity=4, allow_route_change=True)),
    ("2 places, escales", dict(capacity=2, allow_multi_hop=True)),
    ("4 places, détours + escales", dict(capacity=4, allow_route_change=True, allow_multi_hop=True)),
]

MEASURES = ["Distance par passager", "Attente moyenne", "Retard moyen (%)", "Satisfaits (%)", "Servis", "Abandons"]


def run(settings, seed, **common):
    model = TaxiModel(seed=seed, **common, **settings)
    model.run_for(STEPS)
    return model.datacollector.get_model_vars_dataframe().iloc[-1]


def main(**common):
    print("| Configuration | " + " | ".join(MEASURES) + " |")
    print("|---" * (len(MEASURES) + 1) + "|")
    for name, settings in CONFIGS:
        results = [run(settings, seed, **common) for seed in SEEDS]
        cells = []
        for measure in MEASURES:
            values = [r[measure] for r in results]
            cells.append(f"{statistics.mean(values):.1f} ± {statistics.stdev(values):.1f}")
        print(f"| {name} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    print("Table 7 : 8 taxis, p = 0.5")
    main(n_taxis=8, spawn_prob=0.5)
    print("\nTable 8 : forte demande, 4 taxis, p = 1")
    main(n_taxis=4, spawn_prob=1.0)
