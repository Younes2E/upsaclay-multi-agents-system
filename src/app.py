"""Interface web de la simulation.

Lancement :  env\\Scripts\\solara.exe run app.py
Après avoir changé un réglage, cliquer sur RESET pour l'appliquer.

Carte : 1 case grise = 1 bloc, les lignes blanches sont les rues.
    carré jaune          = taxi
    petits ronds noirs   = passagers à bord (un rond par passager)
    rond rouge           = passager qui attend un taxi
    rond bleu            = passager qui marche vers un bloc voisin
"""

import solara
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from mesa.visualization import SolaraViz
from mesa.visualization.utils import update_counter

from taxi_model import TaxiModel

# Position des sièges dans le carré du taxi (décalage par rapport au centre du bloc)
SEATS = [(-0.15, 0.15), (0.15, 0.15), (-0.15, -0.15), (0.15, -0.15)]

# Les figures ont une taille fixe en pixels (dpi 100) : Mesa range chaque figure
# dans une case d'environ 390 px de haut, qu'elle ne doit pas dépasser.
DPI = 100


def draw_city(fig, model):
    """Dessine la ville, les agents et la légende."""
    width, height = model.grid.width, model.grid.height
    ax = fig.add_axes([0.01, 0.03, 0.66, 0.94])

    # Taille d'un bloc en points, pour que taxis et passagers tiennent dans leur bloc
    fig_w, fig_h = fig.get_size_inches()
    cell = min(fig_w * 0.66 / width, fig_h * 0.94 / height) * 72
    taxi_size, person_size, seat_size = (0.75 * cell) ** 2, (0.32 * cell) ** 2, (0.17 * cell) ** 2

    # Blocs gris séparés par des rues blanches
    ax.set_facecolor("#cfcfcf")
    for x in range(width + 1):
        ax.axvline(x - 0.5, color="white", linewidth=2)
    for y in range(height + 1):
        ax.axhline(y - 0.5, color="white", linewidth=2)

    # Taxis et passagers à bord
    seats_x, seats_y = [], []
    for taxi in model.taxis:
        x, y = taxi.pos
        ax.scatter(x, y, marker="s", s=taxi_size, color="gold", edgecolors="black", linewidths=1, zorder=2)
        for k, _ in enumerate(taxi.onboard):
            dx, dy = SEATS[k % len(SEATS)]
            seats_x.append(x + dx)
            seats_y.append(y + dy)
    ax.scatter(seats_x, seats_y, s=seat_size, color="black", zorder=3)

    # Passagers dans la rue (ceux à bord sont déjà dessinés dans leur taxi)
    in_taxi = {p for taxi in model.taxis for p in taxi.onboard}
    for passenger in model.passengers:
        if passenger in in_taxi:
            continue
        color = "tab:blue" if passenger.state == "WALKING" else "tab:red"
        ax.scatter(*passenger.pos, s=person_size, color=color, edgecolors="white", linewidths=0.5, zorder=4)

    ax.set_xlim(-0.5, width - 0.5)
    ax.set_ylim(-0.5, height - 0.5)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])

    legend = [
        Line2D([], [], marker="s", linestyle="", markersize=11, markerfacecolor="gold",
               markeredgecolor="black", label="taxi"),
        Line2D([], [], marker="o", linestyle="", markersize=4, color="black", label="passager à bord"),
        Line2D([], [], marker="o", linestyle="", markersize=7, color="tab:red", label="passager qui attend"),
        Line2D([], [], marker="o", linestyle="", markersize=7, color="tab:blue", label="passager à pied"),
        Line2D([], [], color="white", linewidth=3, label="rue"),
        Line2D([], [], marker="s", linestyle="", markersize=11, markerfacecolor="#cfcfcf",
               markeredgecolor="white", markeredgewidth=1.5, label="bloc"),
    ]
    # Fond gris comme la carte, sinon la ligne blanche « rue » serait invisible
    ax.legend(handles=legend, loc="upper left", bbox_to_anchor=(1.03, 1.0), fontsize=9,
              facecolor="#cfcfcf", edgecolor="#cfcfcf", framealpha=1)


@solara.component
def CityMap(model):
    update_counter.get()  # redessine à chaque step
    # Une nouvelle figure à chaque fois (Figure() et non plt.figure(), cf. séance 4)
    fig = Figure(figsize=(8, 3.7), dpi=DPI)
    draw_city(fig, model)
    solara.FigureMatplotlib(fig, format="png", dpi=DPI)


def make_plot(measures):
    """Courbe d'une ou plusieurs mesures du DataCollector ({nom: couleur})."""

    @solara.component
    def Plot(model):
        update_counter.get()
        data = model.datacollector.get_model_vars_dataframe()
        fig = Figure(figsize=(6, 3.4), dpi=DPI)
        ax = fig.subplots()
        for name, color in measures.items():
            ax.plot(data.index, data[name], color=color, label=name)
        ax.set_xlabel("Step")
        ax.legend(loc="upper left", fontsize=8)
        fig.tight_layout()
        solara.FigureMatplotlib(fig, format="png", dpi=DPI)

    return Plot


components = [
    CityMap,
    make_plot({"Passagers en attente": "tab:red", "Taxis libres": "goldenrod"}),
    make_plot({"Satisfaits (%)": "tab:green", "Retard moyen (%)": "tab:purple"}),
    make_plot({"Distance par passager": "tab:brown"}),
]

model_params = {
    "n_taxis": {"type": "SliderInt", "value": 8, "label": "Nombre de taxis", "min": 1, "max": 30, "step": 1},
    "spawn_prob": {
        "type": "SliderFloat", "value": 0.5, "label": "Proba. nouveau passager",
        "min": 0.1, "max": 1.0, "step": 0.05,
    },
    "capacity": {"type": "SliderInt", "value": 1, "label": "Passagers max par taxi", "min": 1, "max": 4, "step": 1},
    "allow_route_change": {"type": "Checkbox", "value": False, "label": "Détours autorisés (changement de route)"},
    "allow_multi_hop": {"type": "Checkbox", "value": False, "label": "Escales et marche autorisées (multi-hop)"},
    "tolerance": {
        "type": "SliderFloat", "value": 0.2, "label": "Retard accepté (0.2 = 20 %)",
        "min": 0.0, "max": 2.0, "step": 0.1,
    },
    "max_wait": {"type": "SliderInt", "value": 20, "label": "Attente max avant abandon", "min": 5, "max": 60, "step": 5},
}

page = SolaraViz(TaxiModel(), components=components, model_params=model_params, name="Taxis partagés")
page  # noqa: B018  (requis par `solara run`)
