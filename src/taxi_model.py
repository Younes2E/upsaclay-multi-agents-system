"""Simulation de taxis partagés avec Mesa.

La ville est une MultiGrid de 15 x 10 blocs (1 case = 1 pâté de maisons).
Passer à un bloc voisin (haut, bas, gauche, droite) prend 1 step en taxi et
WALK_TIME steps à pied. Tous les taxis ont la même vitesse.

Communication (un message envoyé au step t est lu au step t+1) :
    passager -> tous les taxis : REQUEST(position, destination, heure limite de prise en charge)
    taxi     -> passager       : OFFER(arrivée estimée)    (pas de réponse si impossible)
    passager -> un taxi        : ACCEPT
    taxi     -> passager       : CONFIRM(point de rendez-vous) ou SORRY
    taxi     -> passager       : PICKUP, puis DROPOFF
"""

from dataclasses import dataclass, field

import mesa
from mesa.space import MultiGrid

WALK_TIME = 2  # steps pour marcher jusqu'à un bloc voisin


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def next_cell(a, b):
    """Bloc suivant sur le chemin de a vers b : d'abord en x, puis en y."""
    x, y = a
    if x != b[0]:
        return (x + (1 if b[0] > x else -1), y)
    return (x, y + (1 if b[1] > y else -1))


def path(a, b):
    """Blocs traversés pour aller de a (exclu) à b (inclus)."""
    cells = []
    while a != b:
        a = next_cell(a, b)
        cells.append(a)
    return cells


# --------------------------------------------------------------------------- #
#  Boîte aux lettres
# --------------------------------------------------------------------------- #


@dataclass
class Message:
    kind: str
    sender: "MailboxAgent"
    content: dict = field(default_factory=dict)


class MailboxAgent(mesa.Agent):
    """Agent qui communique par messages.

    Les messages reçus pendant un step ne sont lus qu'au step suivant : ainsi,
    l'ordre (aléatoire) dans lequel Mesa fait jouer les agents ne change rien.
    """

    def __init__(self, model):
        super().__init__(model)
        self.inbox = []  # messages à lire pendant ce step
        self.incoming = []  # messages reçus pendant ce step

    def send(self, receiver, kind, **content):
        receiver.receive(Message(kind, self, content))

    def receive(self, message):
        self.incoming.append(message)

    def open_mailbox(self):
        """Appelé par le modèle au début de chaque step."""
        self.inbox, self.incoming = self.incoming, []


# --------------------------------------------------------------------------- #
#  Taxi
# --------------------------------------------------------------------------- #


@dataclass(eq=False)
class Stop:
    """Un arrêt de la tournée d'un taxi."""

    kind: str  # "pickup" ou "dropoff"
    passenger: "Passenger"
    pos: tuple
    ready: int = 0  # pickup : step à partir duquel le passager sera là
    deadline: float = float("inf")  # step au plus tard (tolérance de retard)


class Taxi(MailboxAgent):
    def __init__(self, model):
        super().__init__(model)
        self.route = []  # arrêts à faire, dans l'ordre
        self.onboard = []  # passagers à bord
        self.distance = 0  # blocs parcourus
        self.distance_empty = 0  # blocs parcourus sans passager

    def step(self):
        messages = self.inbox  # perception : la boîte aux lettres
        self.answer(messages)  # délibération : quelles demandes accepter
        self.drive()  # action : avancer d'un bloc et faire les arrêts

    # -- Communication ------------------------------------------------------ #

    def answer(self, messages):
        for msg in messages:
            request = dict(msg.content, passenger=msg.sender)
            if msg.kind == "REQUEST":
                # Le passager lira la confirmation dans 3 steps
                plan = self.plan(request, reply_delay=3)
                if plan:
                    self.send(msg.sender, "OFFER", request_id=request["request_id"], arrival=plan["arrival"])
            elif msg.kind == "ACCEPT":
                # On recalcule : un autre passager a pu être accepté entre-temps
                plan = self.plan(request, reply_delay=1)
                if plan:
                    self.commit(plan, request)
                    self.send(msg.sender, "CONFIRM", request_id=request["request_id"], meet=plan["meet"])
                else:
                    self.send(msg.sender, "SORRY", request_id=request["request_id"])

    # -- Planification ------------------------------------------------------ #

    def simulate(self, route):
        """Step de passage à chaque arrêt, ou None si le taxi déborde."""
        t, pos, load = self.model.steps, self.pos, len(self.onboard)
        times = []
        for stop in route:
            t += manhattan(pos, stop.pos)
            pos = stop.pos
            if stop.kind == "pickup":
                t = max(t, stop.ready)  # on attend le passager s'il n'est pas là
                load += 1
                if load > self.model.capacity:
                    return None
            else:
                load -= 1
            times.append(t)
        return times

    def plan(self, request, reply_delay):
        """Meilleure façon d'ajouter ce passager à la tournée (ou None).

        On essaie toutes les positions d'insertion de la prise en charge et de
        la dépose, et on garde celle qui fait arriver le passager le plus tôt.
        """
        model = self.model
        passenger, origin, dest = request["passenger"], request["pos"], request["destination"]
        old_times = dict(zip(self.route, self.simulate(self.route) or []))

        # Où le prendre : chez lui, ou (multi-hop) à un bloc voisin où il marche
        meets = [origin]
        # Où le déposer : à destination, ou (multi-hop) à une escale sur notre chemin
        drops = [dest]
        if model.allow_multi_hop:
            meets += model.grid.get_neighborhood(origin, moore=False)
            escale = self.escale_point(dest)
            if manhattan(escale, dest) < manhattan(origin, dest) - 1:
                drops.append(escale)

        best = None
        n = len(self.route)
        for meet in meets:
            # S'il marche, il part après avoir lu la confirmation ; +1 car le taxi
            # peut jouer avant lui dans le step où il arrive
            walking = meet != origin
            ready = model.steps + (reply_delay + WALK_TIME + 1 if walking else 0)
            for drop in drops:
                if drop == meet:
                    continue
                pickup = Stop("pickup", passenger, meet, ready)
                dropoff = Stop("dropoff", passenger, drop)
                for i in range(n + 1):
                    for j in range(i, n + 1):
                        route = self.route[:i] + [pickup] + self.route[i:j] + [dropoff] + self.route[j:]
                        times = self.simulate(route)
                        if times is None or not self.keeps_promises(route, times, old_times):
                            continue
                        if times[i] > request["deadline"]:
                            continue  # le passager n'attendra pas plus de max_wait steps
                        # Arrivée estimée ; après une escale, on compte le reste comme
                        # si un autre taxi attendait (estimation optimiste)
                        arrival = times[j + 1] + manhattan(drop, dest)
                        score = arrival + (0.5 if drop != dest else 0)  # à égalité, trajet direct
                        if best is None or score < best["score"]:
                            best = {"route": route, "times": times, "arrival": arrival,
                                    "score": score, "meet": meet, "i": i, "j": j + 1}
        return best

    def keeps_promises(self, route, times, old_times):
        """Les passagers déjà acceptés ne doivent pas trop être retardés."""
        for stop, t in zip(route, times):
            if stop in old_times:
                if self.model.allow_route_change:
                    limit = stop.deadline  # retard toléré
                else:
                    limit = old_times[stop]  # aucun retard : la route ne change pas
                if t > limit:
                    return False
        return True

    def escale_point(self, dest):
        """Bloc de notre chemin prévu le plus proche de la destination."""
        cells, pos = [self.pos], self.pos
        for stop in self.route:
            cells += path(pos, stop.pos)
            pos = stop.pos
        return min(cells, key=lambda c: manhattan(c, dest))

    def commit(self, plan, request):
        """Adopte la nouvelle tournée et fixe la tolérance du nouveau passager."""
        slack = self.model.tolerance * manhattan(request["pos"], request["destination"])
        pickup, dropoff = plan["route"][plan["i"]], plan["route"][plan["j"]]
        # Les détours suivants ne doivent ni dépasser l'attente max, ni la tolérance
        pickup.deadline = min(plan["times"][plan["i"]] + slack, request["deadline"])
        dropoff.deadline = plan["times"][plan["j"]] + slack
        self.route = plan["route"]

    # -- Déplacement --------------------------------------------------------- #

    def drive(self):
        if self.serve_stops():
            return  # faire monter ou descendre quelqu'un sur place occupe le step
        if self.route and self.pos != self.route[0].pos:
            self.model.move_vehicle(self, next_cell(self.pos, self.route[0].pos))
            self.distance += 1
            if not self.onboard:
                self.distance_empty += 1
            self.serve_stops()

    def serve_stops(self):
        """Fait les arrêts prévus dans ce bloc. Renvoie True si au moins un a été fait."""
        served = False
        while self.route and self.route[0].pos == self.pos:
            stop = self.route[0]
            if stop.kind == "pickup":
                # Perception locale : le passager est-il dans mon bloc ?
                if stop.passenger not in self.model.grid.get_cell_list_contents([self.pos]):
                    break  # pas encore arrivé (il marche) : on l'attend
                self.onboard.append(stop.passenger)
                self.send(stop.passenger, "PICKUP", time=self.model.steps)
            else:
                self.onboard.remove(stop.passenger)
                self.send(stop.passenger, "DROPOFF", time=self.model.steps)
            self.route.pop(0)
            served = True
        return served


# --------------------------------------------------------------------------- #
#  Passager
# --------------------------------------------------------------------------- #


class Passenger(MailboxAgent):
    """États : SEARCHING -> WAITING_OFFERS -> WAITING_CONFIRM -> (WALKING) ->
    WAITING_TAXI -> ON_BOARD -> arrivé (ou nouvelle recherche après une escale)."""

    def __init__(self, model, origin, destination):
        super().__init__(model)
        self.origin = origin
        self.destination = destination
        self.state = "SEARCHING"
        self.request_id = 0  # numéro de la demande en cours
        self.t_request = model.steps  # première demande
        self.t_search = model.steps  # début de la recherche en cours
        self.t_sent = None  # envoi de la dernière demande
        self.t_pickup = None  # première montée dans un taxi
        self.hops = 0  # nombre de taxis pris
        self.walk_timer = 0
        self.walk_target = None
        self.after_walk = None  # "WAITING_TAXI" ou "ARRIVED"

    def step(self):
        # Perception : on ignore les réponses à d'anciennes demandes
        messages = [m for m in self.inbox if m.content.get("request_id", self.request_id) == self.request_id]
        by_kind = {m.kind: m for m in messages}
        offers = [m for m in messages if m.kind == "OFFER"]

        # Événements physiques, quel que soit l'état (les deux peuvent arriver
        # au même step si le trajet ne fait qu'un bloc)
        if "PICKUP" in by_kind:
            self.state = "ON_BOARD"
            self.hops += 1
            if self.t_pickup is None:
                self.t_pickup = by_kind["PICKUP"].content["time"]
        if "DROPOFF" in by_kind:
            self.get_off(by_kind["DROPOFF"].content["time"])
        if "PICKUP" in by_kind or "DROPOFF" in by_kind:
            return

        # Délibération + action selon l'état
        if self.state == "SEARCHING":
            self.send_request()
        elif self.state == "WAITING_OFFERS":
            if offers:
                best = min(offers, key=lambda m: m.content["arrival"])
                self.send(best.sender, "ACCEPT", **self.request_content())
                self.state = "WAITING_CONFIRM"
            elif self.model.steps - self.t_sent >= 2:  # les offres auraient dû arriver
                self.send_request()
        elif self.state == "WAITING_CONFIRM":
            if "CONFIRM" in by_kind:
                meet = by_kind["CONFIRM"].content["meet"]
                if meet == self.pos:
                    self.state = "WAITING_TAXI"
                else:
                    self.walk_to(meet, then="WAITING_TAXI")
            elif "SORRY" in by_kind:
                self.send_request()
        elif self.state == "WALKING":
            self.walk_timer -= 1
            if self.walk_timer == 0:
                self.model.grid.move_agent(self, self.walk_target)
                if self.after_walk == "ARRIVED":
                    self.model.record_trip(self, self.model.steps)
                else:
                    self.state = self.after_walk

    def request_content(self):
        return {
            "request_id": self.request_id,
            "pos": self.pos,
            "destination": self.destination,
            "deadline": self.t_search + self.model.max_wait,  # pris en charge au plus tard à ce step
        }

    def send_request(self):
        if self.model.steps - self.t_search >= self.model.max_wait:
            self.model.record_abandon(self)
            return
        self.request_id += 1
        for taxi in self.model.taxis:
            self.send(taxi, "REQUEST", **self.request_content())
        self.t_sent = self.model.steps
        self.state = "WAITING_OFFERS"

    def walk_to(self, target, then):
        self.state = "WALKING"
        self.walk_timer = WALK_TIME
        self.walk_target = target
        self.after_walk = then

    def get_off(self, time):
        remaining = manhattan(self.pos, self.destination)
        if remaining == 0:
            self.model.record_trip(self, time)
        elif remaining == 1:
            self.walk_to(self.destination, then="ARRIVED")  # dernier bloc à pied
        else:
            self.state = "SEARCHING"  # escale : on cherche un autre taxi
            self.t_search = self.model.steps
            self.send_request()


# --------------------------------------------------------------------------- #
#  Modèle (environnement)
# --------------------------------------------------------------------------- #


def mean(values):
    return sum(values) / len(values) if values else 0.0


class TaxiModel(mesa.Model):
    def __init__(
        self,
        n_taxis=8,
        spawn_prob=0.5,
        capacity=1,
        allow_route_change=False,
        allow_multi_hop=False,
        tolerance=0.2,
        max_wait=20,
        width=15,
        height=10,
        seed=None,
    ):
        """
        Args:
            n_taxis: nombre de taxis.
            spawn_prob: probabilité qu'un nouveau passager apparaisse à chaque step.
            capacity: nombre maximal de passagers par taxi.
            allow_route_change: un taxi peut faire un détour pour prendre quelqu'un.
            allow_multi_hop: escales et marche (jusqu'à un bloc voisin) autorisées.
            tolerance: retard accepté par rapport au trajet direct (0.2 = 20 %).
            max_wait: steps sans taxi avant qu'un passager abandonne.
        """
        super().__init__(rng=seed)
        self.spawn_prob = spawn_prob
        self.capacity = capacity
        self.allow_route_change = allow_route_change
        self.allow_multi_hop = allow_multi_hop
        self.tolerance = tolerance
        self.max_wait = max_wait

        self.grid = MultiGrid(width, height, torus=False)
        for _ in range(n_taxis):
            self.grid.place_agent(Taxi(self), self.random_cell())

        self.trips = []  # une entrée par passager arrivé
        self.n_abandoned = 0

        self.datacollector = mesa.DataCollector(
            model_reporters={
                "Passagers en attente": lambda m: sum(p.state != "ON_BOARD" for p in m.passengers),
                "Taxis libres": lambda m: sum(not t.route for t in m.taxis),
                "Satisfaits (%)": TaxiModel.happy_rate,
                "Retard moyen (%)": lambda m: 100 * mean([t["delay"] / t["direct"] for t in m.trips]),
                "Attente moyenne": lambda m: mean([t["wait"] for t in m.trips]),
                "Distance par passager": TaxiModel.distance_per_trip,
                "Servis": lambda m: len(m.trips),
                "Abandons": lambda m: m.n_abandoned,
            }
        )
        self.datacollector.collect(self)

    @property
    def taxis(self):
        return self.agents_by_type[Taxi]

    @property
    def passengers(self):
        return self.agents_by_type.get(Passenger, [])

    def random_cell(self):
        return (self.random.randrange(self.grid.width), self.random.randrange(self.grid.height))

    def step(self):
        self.agents.do("open_mailbox")
        if self.random.random() < self.spawn_prob:
            origin, destination = self.random_cell(), self.random_cell()
            if origin != destination:
                self.grid.place_agent(Passenger(self, origin, destination), origin)
        self.agents.shuffle_do("step")
        self.datacollector.collect(self)

    def move_vehicle(self, taxi, pos):
        """L'environnement déplace le taxi et les passagers qui sont dedans."""
        self.grid.move_agent(taxi, pos)
        for passenger in taxi.onboard:
            self.grid.move_agent(passenger, pos)

    # -- Résultats (appelé par les passagers qui quittent la simulation) ----- #

    def record_trip(self, passenger, t_arrival):
        # Trajet = de la première montée à l'arrivée (escales et marche finale comprises).
        # L'attente est mesurée à part : elle est bornée par max_wait.
        ride = t_arrival - passenger.t_pickup
        direct = manhattan(passenger.origin, passenger.destination)
        self.trips.append(
            {
                "wait": passenger.t_pickup - passenger.t_request,
                "ride": ride,
                "direct": direct,
                "delay": ride - direct,
                "happy": ride <= (1 + self.tolerance) * direct,
                "hops": passenger.hops,
            }
        )
        self.leave(passenger)

    def record_abandon(self, passenger):
        self.n_abandoned += 1
        self.leave(passenger)

    def leave(self, passenger):
        self.grid.remove_agent(passenger)
        passenger.remove()

    # -- Indicateurs ---------------------------------------------------------- #

    def happy_rate(self):
        finished = len(self.trips) + self.n_abandoned
        return 100 * sum(t["happy"] for t in self.trips) / finished if finished else 0.0

    def distance_per_trip(self):
        return sum(t.distance for t in self.taxis) / len(self.trips) if self.trips else 0.0
