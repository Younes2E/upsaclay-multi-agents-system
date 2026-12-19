# Foundations of Agent-based Systems Project

Younes Boufouss - M1 AI - Université Paris-Saclay

## Installation and launch

Requires Python 3.12 or later (needed by Mesa 3.5.1).

Windows:

```powershell
python -m venv env
env\Scripts\pip install -r requirements.txt
env\Scripts\solara.exe run src/app.py   # interface
env\Scripts\python.exe src/experiments.py             # results tables (Tables 7 and 8 of the report)
```

Linux / macOS:

```bash
python3 -m venv env
env/bin/pip install -r requirements.txt
env/bin/solara run src/app.py
env/bin/python src/experiments.py
```

## Using the interface

> **Important: a new setting is only applied when you click RESET.**
> Moving a slider or ticking a box does nothing to the simulation that is running.

## Files

| File                    | Content                                                       |
| ----------------------- | ------------------------------------------------------------- |
| `src/taxi_model.py`   | the model: taxis, passengers, messages, city                  |
| `src/app.py`          | the interface (Solara)                                        |
| `src/experiments.py`  | every configuration over 10 seeds, mean ± standard deviation |
| `requirements.txt`    | library versions                                              |
| `docs/report_mas.pdf` | the report                                                    |
