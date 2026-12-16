import hashlib
import hmac
import json
import os
import random
import secrets
import sqlite3
from flask import Flask, jsonify, render_template, request, send_from_directory, session

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

app = Flask(__name__)
app.secret_key = os.environ.get("PANCHINA_SECRET", "panchina-2011-chiave-locale-cambia-in-prod")

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panchina_2011.db")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

USE_POSTGRES = bool(DATABASE_URL and psycopg2 is not None)
MAX_CAREERS_PER_USER = 5
TOTAL_MATCHDAYS = 38
SUPERCOPPA_MATCHDAY = 15

PITCH_ZONES = ["POR", "TD", "DC", "TS", "CEN", "AD", "AS", "ATT"]


class DBWrapper:
    def __init__(self, conn, is_pg: bool):
        self.conn = conn
        self.is_pg = is_pg

    def _adapt_sql(self, sql: str) -> str:
        if not self.is_pg:
            return sql
        return sql.replace("?", "%s")

    def execute(self, sql: str, params=()):
        adapted = self._adapt_sql(sql)
        if self.is_pg:
            cur = self.conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(adapted, params)
            return cur
        return self.conn.execute(adapted, params)

    def commit(self):
        self.conn.commit()

    def close(self):
        self.conn.close()


def get_db() -> DBWrapper:
    if USE_POSTGRES:
        conn = psycopg2.connect(DATABASE_URL)
        return DBWrapper(conn, True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return DBWrapper(conn, False)


FORMATIONS = {
    "4-4-2": {"POR": 1, "DIF": 4, "CEN": 4, "ATT": 2, "desc": "Equilibrato, solido sulle fasce e compatto tra i reparti."},
    "4-3-3": {"POR": 1, "DIF": 4, "CEN": 3, "ATT": 3, "desc": "Offensivo e verticale, esalta gli esterni e le punte."},
    "3-5-2": {"POR": 1, "DIF": 3, "CEN": 5, "ATT": 2, "desc": "Padrone del centrocampo, ideale per costruire gioco e palleggio."},
    "4-2-3-1": {"POR": 1, "DIF": 4, "CEN": 5, "ATT": 1, "desc": "Trequarti creativa dietro una punta centrale, ottimo controllo."},
}

STADIUMS = {
    "Juventus": "Juventus Stadium",
    "Milan": "San Siro",
    "Inter": "San Siro",
    "Napoli": "Stadio San Paolo",
    "Udinese": "Stadio Friuli",
    "Roma": "Stadio Olimpico",
    "Lazio": "Stadio Olimpico",
    "Fiorentina": "Stadio Artemio Franchi",
    "Palermo": "Stadio Renzo Barbera",
    "Genoa": "Stadio Luigi Ferraris",
    "Parma": "Stadio Ennio Tardini",
    "Bologna": "Stadio Renato Dall'Ara",
    "Cagliari": "Stadio Sant'Elia",
    "Chievo": "Stadio Marcantonio Bentegodi",
    "Catania": "Stadio Angelo Massimino",
    "Atalanta": "Stadio Atleti Azzurri d'Italia",
    "Siena": "Stadio Artemio Franchi (Siena)",
    "Lecce": "Stadio Via del Mare",
    "Novara": "Stadio Silvio Piola",
    "Cesena": "Stadio Dino Manuzzi",
    "Torino": "Stadio Olimpico di Torino",
    "Sampdoria": "Stadio Luigi Ferraris",
    "Pescara": "Stadio Adriatico",
    "Verona": "Stadio Marcantonio Bentegodi",
    "Padova": "Stadio Euganeo",
    "Brescia": "Stadio Mario Rigamonti",
    "Varese": "Stadio Franco Ossola",
    "Reggina": "Stadio Oreste Granillo",
    "AlbinoLeffe": "Stadio Atleti Azzurri d'Italia",
    "Ascoli": "Stadio Cino e Lillo Del Duca",
    "Bari": "Stadio San Nicola",
    "Cittadella": "Stadio Pier Cesare Tombolato",
    "Crotone": "Stadio Ezio Scida",
    "Empoli": "Stadio Carlo Castellani",
    "Grosseto": "Stadio Carlo Zecchini",
    "Gubbio": "Stadio Pietro Barbetti",
    "Juve Stabia": "Stadio Romeo Menti (Castellammare)",
    "Livorno": "Stadio Armando Picchi",
    "Modena": "Stadio Alberto Braglia",
    "Nocerina": "Stadio San Francesco d'Assisi",
    "Sassuolo": "Stadio Alberto Braglia",
    "Vicenza": "Stadio Romeo Menti (Vicenza)",
}

TEAM_OBJECTIVES = {
    "Juventus": {"target_pos": 2, "label": "Top 2 / Corsa Scudetto", "bonus": 10.0},
    "Milan": {"target_pos": 2, "label": "Top 2 / Corsa Scudetto", "bonus": 10.0},
    "Inter": {"target_pos": 3, "label": "Podio Champions (Top 3)", "bonus": 8.5},
    "Napoli": {"target_pos": 4, "label": "Zona Europa (Top 4)", "bonus": 8.0},
    "Roma": {"target_pos": 5, "label": "Qualificazione Europea (Top 5)", "bonus": 7.5},
    "Lazio": {"target_pos": 6, "label": "Qualificazione Europea (Top 6)", "bonus": 7.0},
    "Udinese": {"target_pos": 6, "label": "Qualificazione Europea (Top 6)", "bonus": 7.0},
    "Fiorentina": {"target_pos": 8, "label": "Parte Sinistra (Top 8)", "bonus": 6.0},
    "Palermo": {"target_pos": 10, "label": "Metà Classifica (Top 10)", "bonus": 5.5},
    "Genoa": {"target_pos": 11, "label": "Salvezza Tranquilla (Top 11)", "bonus": 5.0},
    "Parma": {"target_pos": 12, "label": "Salvezza Tranquilla (Top 12)", "bonus": 5.0},
    "Bologna": {"target_pos": 14, "label": "Salvezza (Top 14)", "bonus": 4.5},
    "Cagliari": {"target_pos": 14, "label": "Salvezza (Top 14)", "bonus": 4.5},
    "Chievo": {"target_pos": 15, "label": "Salvezza (Top 15)", "bonus": 4.5},
    "Catania": {"target_pos": 13, "label": "Salvezza (Top 13)", "bonus": 4.5},
    "Atalanta": {"target_pos": 15, "label": "Salvezza (Top 15)", "bonus": 5.0},
    "Siena": {"target_pos": 17, "label": "Permanenza in Serie A (Top 17)", "bonus": 4.5},
    "Lecce": {"target_pos": 17, "label": "Permanenza in Serie A (Top 17)", "bonus": 4.5},
    "Novara": {"target_pos": 17, "label": "Miracolo Salvezza (Top 17)", "bonus": 5.5},
    "Cesena": {"target_pos": 17, "label": "Permanenza in Serie A (Top 17)", "bonus": 4.5},
    "Torino": {"target_pos": 2, "label": "Promozione Diretta in Serie A (Top 2)", "bonus": 6.0},
    "Sampdoria": {"target_pos": 3, "label": "Promozione in Serie A (Top 3)", "bonus": 6.0},
    "Pescara": {"target_pos": 3, "label": "Promozione in Serie A (Top 3)", "bonus": 5.5},
    "Verona": {"target_pos": 3, "label": "Corsa Promozione (Top 3)", "bonus": 5.0},
    "Padova": {"target_pos": 4, "label": "Alta Classifica Serie B (Top 4)", "bonus": 4.5},
    "Brescia": {"target_pos": 4, "label": "Alta Classifica Serie B (Top 4)", "bonus": 4.5},
    "Varese": {"target_pos": 5, "label": "Zona Playoff Serie B (Top 5)", "bonus": 4.0},
    "Reggina": {"target_pos": 5, "label": "Zona Playoff Serie B (Top 5)", "bonus": 4.0},
    "AlbinoLeffe": {"target_pos": 16, "label": "Salvezza in Serie B (Top 16)", "bonus": 3.5},
    "Ascoli": {"target_pos": 15, "label": "Salvezza Tranquilla Serie B (Top 15)", "bonus": 3.5},
    "Bari": {"target_pos": 6, "label": "Zona Playoff Serie B (Top 6)", "bonus": 4.5},
    "Cittadella": {"target_pos": 14, "label": "Metà Classifica Serie B (Top 14)", "bonus": 3.5},
    "Crotone": {"target_pos": 14, "label": "Metà Classifica Serie B (Top 14)", "bonus": 3.5},
    "Empoli": {"target_pos": 12, "label": "Parte Sinistra Serie B (Top 12)", "bonus": 4.0},
    "Grosseto": {"target_pos": 13, "label": "Salvezza Tranquilla Serie B (Top 13)", "bonus": 3.5},
    "Gubbio": {"target_pos": 17, "label": "Permanenza in Serie B (Top 17)", "bonus": 3.5},
    "Juve Stabia": {"target_pos": 12, "label": "Parte Sinistra Serie B (Top 12)", "bonus": 4.0},
    "Livorno": {"target_pos": 8, "label": "Corsa Playoff Serie B (Top 8)", "bonus": 4.0},
    "Modena": {"target_pos": 13, "label": "Salvezza Tranquilla Serie B (Top 13)", "bonus": 3.5},
    "Nocerina": {"target_pos": 17, "label": "Permanenza in Serie B (Top 17)", "bonus": 3.5},
    "Sassuolo": {"target_pos": 5, "label": "Zona Playoff Serie B (Top 5)", "bonus": 4.5},
    "Vicenza": {"target_pos": 15, "label": "Salvezza Tranquilla Serie B (Top 15)", "bonus": 3.5},
}

SERIE_A_2011_12 = {
    "Juventus": {
        "citta": "Torino",
        "budget_base": 45.0,
        "rosa": [
            {"nome": "Gianluigi Buffon", "ruolo": "POR", "valore": 14.0, "overall": 88},
            {"nome": "Marco Storari", "ruolo": "POR", "valore": 3.5, "overall": 78},
            {"nome": "Andrea Barzagli", "ruolo": "DIF", "valore": 9.0, "overall": 84},
            {"nome": "Leonardo Bonucci", "ruolo": "DIF", "valore": 12.0, "overall": 82},
            {"nome": "Giorgio Chiellini", "ruolo": "DIF", "valore": 22.0, "overall": 86},
            {"nome": "Stephan Lichtsteiner", "ruolo": "DIF", "valore": 11.5, "overall": 82},
            {"nome": "Martin Caceres", "ruolo": "DIF", "valore": 8.0, "overall": 79},
            {"nome": "Paolo De Ceglie", "ruolo": "DIF", "valore": 4.5, "overall": 76},
            {"nome": "Andrea Pirlo", "ruolo": "CEN", "valore": 15.0, "overall": 87},
            {"nome": "Claudio Marchisio", "ruolo": "CEN", "valore": 24.0, "overall": 85},
            {"nome": "Arturo Vidal", "ruolo": "CEN", "valore": 22.0, "overall": 85},
            {"nome": "Simone Pepe", "ruolo": "CEN", "valore": 8.5, "overall": 79},
            {"nome": "Emanuele Giaccherini", "ruolo": "CEN", "valore": 7.5, "overall": 78},
            {"nome": "Marcelo Estigarribia", "ruolo": "CEN", "valore": 4.5, "overall": 75},
            {"nome": "Mirko Vucinic", "ruolo": "ATT", "valore": 18.0, "overall": 83},
            {"nome": "Alessandro Matri", "ruolo": "ATT", "valore": 14.0, "overall": 81},
            {"nome": "Fabio Quagliarella", "ruolo": "ATT", "valore": 13.0, "overall": 82},
            {"nome": "Alessandro Del Piero", "ruolo": "ATT", "valore": 4.5, "overall": 82},
            {"nome": "Marco Borriello", "ruolo": "ATT", "valore": 7.0, "overall": 78},
        ],
    },
    "Milan": {
        "citta": "Milano",
        "budget_base": 40.0,
        "rosa": [
            {"nome": "Christian Abbiati", "ruolo": "POR", "valore": 4.5, "overall": 81},
            {"nome": "Marco Amelia", "ruolo": "POR", "valore": 3.0, "overall": 76},
            {"nome": "Thiago Silva", "ruolo": "DIF", "valore": 32.0, "overall": 89},
            {"nome": "Alessandro Nesta", "ruolo": "DIF", "valore": 4.0, "overall": 82},
            {"nome": "Philippe Mexes", "ruolo": "DIF", "valore": 8.5, "overall": 81},
            {"nome": "Ignazio Abate", "ruolo": "DIF", "valore": 11.0, "overall": 80},
            {"nome": "Gianluca Zambrotta", "ruolo": "DIF", "valore": 2.5, "overall": 77},
            {"nome": "Luca Antonini", "ruolo": "DIF", "valore": 4.0, "overall": 76},
            {"nome": "Mark van Bommel", "ruolo": "CEN", "valore": 3.5, "overall": 80},
            {"nome": "Kevin-Prince Boateng", "ruolo": "CEN", "valore": 19.0, "overall": 84},
            {"nome": "Clarence Seedorf", "ruolo": "CEN", "valore": 3.5, "overall": 81},
            {"nome": "Antonio Nocerino", "ruolo": "CEN", "valore": 9.5, "overall": 80},
            {"nome": "Alberto Aquilani", "ruolo": "CEN", "valore": 9.0, "overall": 80},
            {"nome": "Massimo Ambrosini", "ruolo": "CEN", "valore": 3.0, "overall": 78},
            {"nome": "Urby Emanuelson", "ruolo": "CEN", "valore": 6.5, "overall": 77},
            {"nome": "Zlatan Ibrahimovic", "ruolo": "ATT", "valore": 38.0, "overall": 90},
            {"nome": "Alexandre Pato", "ruolo": "ATT", "valore": 24.0, "overall": 84},
            {"nome": "Antonio Cassano", "ruolo": "ATT", "valore": 13.0, "overall": 83},
            {"nome": "Robinho", "ruolo": "ATT", "valore": 17.0, "overall": 82},
            {"nome": "Stephan El Shaarawy", "ruolo": "ATT", "valore": 9.0, "overall": 77},
        ],
    },
    "Inter": {
        "citta": "Milano",
        "budget_base": 38.0,
        "rosa": [
            {"nome": "Julio Cesar", "ruolo": "POR", "valore": 14.0, "overall": 85},
            {"nome": "Luca Castellazzi", "ruolo": "POR", "valore": 2.0, "overall": 75},
            {"nome": "Walter Samuel", "ruolo": "DIF", "valore": 8.0, "overall": 84},
            {"nome": "Lucio", "ruolo": "DIF", "valore": 9.5, "overall": 84},
            {"nome": "Maicon", "ruolo": "DIF", "valore": 16.0, "overall": 85},
            {"nome": "Javier Zanetti", "ruolo": "DIF", "valore": 5.0, "overall": 83},
            {"nome": "Andrea Ranocchia", "ruolo": "DIF", "valore": 10.5, "overall": 79},
            {"nome": "Cristian Chivu", "ruolo": "DIF", "valore": 5.5, "overall": 78},
            {"nome": "Yuto Nagatomo", "ruolo": "DIF", "valore": 8.0, "overall": 78},
            {"nome": "Esteban Cambiasso", "ruolo": "CEN", "valore": 14.0, "overall": 84},
            {"nome": "Wesley Sneijder", "ruolo": "CEN", "valore": 34.0, "overall": 87},
            {"nome": "Thiago Motta", "ruolo": "CEN", "valore": 13.0, "overall": 83},
            {"nome": "Dejan Stankovic", "ruolo": "CEN", "valore": 4.5, "overall": 79},
            {"nome": "Fredy Guarin", "ruolo": "CEN", "valore": 11.0, "overall": 80},
            {"nome": "Ricardo Alvarez", "ruolo": "CEN", "valore": 8.5, "overall": 77},
            {"nome": "Diego Milito", "ruolo": "ATT", "valore": 16.0, "overall": 85},
            {"nome": "Diego Forlan", "ruolo": "ATT", "valore": 11.0, "overall": 83},
            {"nome": "Giampaolo Pazzini", "ruolo": "ATT", "valore": 15.0, "overall": 81},
            {"nome": "Mauro Zarate", "ruolo": "ATT", "valore": 9.0, "overall": 79},
        ],
    },
    "Napoli": {
        "citta": "Napoli",
        "budget_base": 32.0,
        "rosa": [
            {"nome": "Morgan De Sanctis", "ruolo": "POR", "valore": 6.5, "overall": 81},
            {"nome": "Antonio Rosati", "ruolo": "POR", "valore": 2.0, "overall": 74},
            {"nome": "Paolo Cannavaro", "ruolo": "DIF", "valore": 8.5, "overall": 80},
            {"nome": "Hugo Campagnaro", "ruolo": "DIF", "valore": 8.0, "overall": 80},
            {"nome": "Christian Maggio", "ruolo": "DIF", "valore": 12.0, "overall": 82},
            {"nome": "Salvatore Aronica", "ruolo": "DIF", "valore": 3.5, "overall": 76},
            {"nome": "Federico Fernandez", "ruolo": "DIF", "valore": 5.5, "overall": 76},
            {"nome": "Juan Camilo Zuniga", "ruolo": "DIF", "valore": 8.5, "overall": 79},
            {"nome": "Andrea Dossena", "ruolo": "DIF", "valore": 5.0, "overall": 77},
            {"nome": "Marek Hamsik", "ruolo": "CEN", "valore": 28.0, "overall": 86},
            {"nome": "Gokhan Inler", "ruolo": "CEN", "valore": 14.0, "overall": 82},
            {"nome": "Walter Gargano", "ruolo": "CEN", "valore": 9.0, "overall": 79},
            {"nome": "Blerim Dzemaili", "ruolo": "CEN", "valore": 7.5, "overall": 78},
            {"nome": "Michele Pazienza", "ruolo": "CEN", "valore": 4.0, "overall": 76},
            {"nome": "Edinson Cavani", "ruolo": "ATT", "valore": 34.0, "overall": 87},
            {"nome": "Ezequiel Lavezzi", "ruolo": "ATT", "valore": 25.0, "overall": 85},
            {"nome": "Goran Pandev", "ruolo": "ATT", "valore": 9.0, "overall": 80},
            {"nome": "Eduardo Vargas", "ruolo": "ATT", "valore": 9.5, "overall": 77},
        ],
    },
    "Udinese": {
        "citta": "Udine",
        "budget_base": 20.0,
        "rosa": [
            {"nome": "Samir Handanovic", "ruolo": "POR", "valore": 14.0, "overall": 85},
            {"nome": "Daniele Padelli", "ruolo": "POR", "valore": 1.5, "overall": 72},
            {"nome": "Mehdi Benatia", "ruolo": "DIF", "valore": 12.0, "overall": 82},
            {"nome": "Danilo", "ruolo": "DIF", "valore": 6.5, "overall": 78},
            {"nome": "Maurizio Domizzi", "ruolo": "DIF", "valore": 4.0, "overall": 76},
            {"nome": "Dusan Basta", "ruolo": "DIF", "valore": 6.5, "overall": 78},
            {"nome": "Giovanni Pasquale", "ruolo": "DIF", "valore": 3.5, "overall": 75},
            {"nome": "Mauricio Isla", "ruolo": "CEN", "valore": 13.0, "overall": 81},
            {"nome": "Kwadwo Asamoah", "ruolo": "CEN", "valore": 14.0, "overall": 82},
            {"nome": "Pablo Armero", "ruolo": "CEN", "valore": 10.5, "overall": 80},
            {"nome": "Giampiero Pinzi", "ruolo": "CEN", "valore": 4.5, "overall": 77},
            {"nome": "Emmanuel Badu", "ruolo": "CEN", "valore": 5.0, "overall": 76},
            {"nome": "Roberto Pereyra", "ruolo": "CEN", "valore": 5.5, "overall": 76},
            {"nome": "Antonio Di Natale", "ruolo": "ATT", "valore": 12.0, "overall": 86},
            {"nome": "Antonio Floro Flores", "ruolo": "ATT", "valore": 5.5, "overall": 77},
            {"nome": "Diego Fabbrini", "ruolo": "ATT", "valore": 4.5, "overall": 75},
        ],
    },
    "Roma": {
        "citta": "Roma",
        "budget_base": 30.0,
        "rosa": [
            {"nome": "Maarten Stekelenburg", "ruolo": "POR", "valore": 8.0, "overall": 80},
            {"nome": "Bogdan Lobont", "ruolo": "POR", "valore": 1.5, "overall": 73},
            {"nome": "Simon Kjaer", "ruolo": "DIF", "valore": 9.5, "overall": 79},
            {"nome": "Juan", "ruolo": "DIF", "valore": 6.0, "overall": 80},
            {"nome": "Nicolas Burdisso", "ruolo": "DIF", "valore": 6.5, "overall": 79},
            {"nome": "Gabriel Heinze", "ruolo": "DIF", "valore": 3.5, "overall": 78},
            {"nome": "Aleandro Rosi", "ruolo": "DIF", "valore": 4.0, "overall": 75},
            {"nome": "Jose Angel", "ruolo": "DIF", "valore": 5.0, "overall": 75},
            {"nome": "Daniele De Rossi", "ruolo": "CEN", "valore": 26.0, "overall": 86},
            {"nome": "Miralem Pjanic", "ruolo": "CEN", "valore": 11.0, "overall": 81},
            {"nome": "Fernando Gago", "ruolo": "CEN", "valore": 8.0, "overall": 79},
            {"nome": "Simone Perrotta", "ruolo": "CEN", "valore": 3.0, "overall": 77},
            {"nome": "Erik Lamela", "ruolo": "CEN", "valore": 13.0, "overall": 79},
            {"nome": "Francesco Totti", "ruolo": "ATT", "valore": 10.0, "overall": 85},
            {"nome": "Pablo Daniel Osvaldo", "ruolo": "ATT", "valore": 13.0, "overall": 80},
            {"nome": "Bojan Krkic", "ruolo": "ATT", "valore": 11.0, "overall": 79},
            {"nome": "Fabio Borini", "ruolo": "ATT", "valore": 8.5, "overall": 77},
        ],
    },
    "Lazio": {
        "citta": "Roma",
        "budget_base": 22.0,
        "rosa": [
            {"nome": "Federico Marchetti", "ruolo": "POR", "valore": 7.0, "overall": 80},
            {"nome": "Albano Bizzarri", "ruolo": "POR", "valore": 1.5, "overall": 73},
            {"nome": "Andre Dias", "ruolo": "DIF", "valore": 7.5, "overall": 79},
            {"nome": "Stefan Radu", "ruolo": "DIF", "valore": 8.0, "overall": 79},
            {"nome": "Giuseppe Biava", "ruolo": "DIF", "valore": 4.0, "overall": 77},
            {"nome": "Abdoulay Konko", "ruolo": "DIF", "valore": 5.5, "overall": 77},
            {"nome": "Modibo Diakite", "ruolo": "DIF", "valore": 4.5, "overall": 76},
            {"nome": "Hernanes", "ruolo": "CEN", "valore": 18.0, "overall": 83},
            {"nome": "Cristian Ledesma", "ruolo": "CEN", "valore": 8.5, "overall": 80},
            {"nome": "Stefano Mauri", "ruolo": "CEN", "valore": 7.0, "overall": 79},
            {"nome": "Senad Lulic", "ruolo": "CEN", "valore": 8.5, "overall": 79},
            {"nome": "Alvaro Gonzalez", "ruolo": "CEN", "valore": 5.5, "overall": 77},
            {"nome": "Lorik Cana", "ruolo": "CEN", "valore": 5.0, "overall": 77},
            {"nome": "Miroslav Klose", "ruolo": "ATT", "valore": 8.0, "overall": 83},
            {"nome": "Djibril Cisse", "ruolo": "ATT", "valore": 6.5, "overall": 78},
            {"nome": "Tommaso Rocchi", "ruolo": "ATT", "valore": 3.0, "overall": 76},
        ],
    },
    "Fiorentina": {
        "citta": "Firenze",
        "budget_base": 18.0,
        "rosa": [
            {"nome": "Artur Boruc", "ruolo": "POR", "valore": 5.5, "overall": 79},
            {"nome": "Neto", "ruolo": "POR", "valore": 2.5, "overall": 73},
            {"nome": "Alessandro Gamberini", "ruolo": "DIF", "valore": 6.0, "overall": 78},
            {"nome": "Manuel Pasqual", "ruolo": "DIF", "valore": 5.5, "overall": 77},
            {"nome": "Cesare Natali", "ruolo": "DIF", "valore": 3.5, "overall": 76},
            {"nome": "Matija Nastasic", "ruolo": "DIF", "valore": 6.5, "overall": 76},
            {"nome": "Lorenzo De Silvestri", "ruolo": "DIF", "valore": 5.5, "overall": 76},
            {"nome": "Riccardo Montolivo", "ruolo": "CEN", "valore": 14.0, "overall": 82},
            {"nome": "Valon Behrami", "ruolo": "CEN", "valore": 8.0, "overall": 79},
            {"nome": "Juan Manuel Vargas", "ruolo": "CEN", "valore": 11.5, "overall": 80},
            {"nome": "Andrea Lazzari", "ruolo": "CEN", "valore": 5.0, "overall": 76},
            {"nome": "Adem Ljajic", "ruolo": "CEN", "valore": 7.0, "overall": 76},
            {"nome": "Stevan Jovetic", "ruolo": "ATT", "valore": 20.0, "overall": 83},
            {"nome": "Alessio Cerci", "ruolo": "ATT", "valore": 9.5, "overall": 78},
            {"nome": "Alberto Gilardino", "ruolo": "ATT", "valore": 9.0, "overall": 79},
        ],
    },
    "Palermo": {
        "citta": "Palermo",
        "budget_base": 16.0,
        "rosa": [
            {"nome": "Emiliano Viviano", "ruolo": "POR", "valore": 9.0, "overall": 80},
            {"nome": "Alexandros Tzorvas", "ruolo": "POR", "valore": 2.0, "overall": 73},
            {"nome": "Matias Silvestre", "ruolo": "DIF", "valore": 8.5, "overall": 79},
            {"nome": "Federico Balzaretti", "ruolo": "DIF", "valore": 8.0, "overall": 80},
            {"nome": "Andrea Mantovani", "ruolo": "DIF", "valore": 4.0, "overall": 75},
            {"nome": "Ezequiel Munoz", "ruolo": "DIF", "valore": 4.5, "overall": 75},
            {"nome": "Eros Pisano", "ruolo": "DIF", "valore": 3.5, "overall": 74},
            {"nome": "Josip Ilicic", "ruolo": "CEN", "valore": 11.0, "overall": 80},
            {"nome": "Giulio Migliaccio", "ruolo": "CEN", "valore": 5.5, "overall": 77},
            {"nome": "Edgar Barreto", "ruolo": "CEN", "valore": 5.0, "overall": 76},
            {"nome": "Nicolas Bertolo", "ruolo": "CEN", "valore": 4.0, "overall": 75},
            {"nome": "Eran Zahavi", "ruolo": "CEN", "valore": 4.5, "overall": 75},
            {"nome": "Fabrizio Miccoli", "ruolo": "ATT", "valore": 6.0, "overall": 82},
            {"nome": "Abel Hernandez", "ruolo": "ATT", "valore": 11.5, "overall": 78},
            {"nome": "Igor Budan", "ruolo": "ATT", "valore": 3.0, "overall": 74},
        ],
    },
    "Genoa": {
        "citta": "Genova",
        "budget_base": 15.0,
        "rosa": [
            {"nome": "Sebastien Frey", "ruolo": "POR", "valore": 6.0, "overall": 80},
            {"nome": "Cristiano Lupatelli", "ruolo": "POR", "valore": 1.0, "overall": 71},
            {"nome": "Kakha Kaladze", "ruolo": "DIF", "valore": 2.0, "overall": 76},
            {"nome": "Andreas Granqvist", "ruolo": "DIF", "valore": 6.5, "overall": 77},
            {"nome": "Luca Antonelli", "ruolo": "DIF", "valore": 5.5, "overall": 76},
            {"nome": "Giandomenico Mesto", "ruolo": "DIF", "valore": 4.5, "overall": 76},
            {"nome": "Dario Dainelli", "ruolo": "DIF", "valore": 3.0, "overall": 75},
            {"nome": "Miguel Veloso", "ruolo": "CEN", "valore": 10.5, "overall": 80},
            {"nome": "Juraj Kucka", "ruolo": "CEN", "valore": 8.5, "overall": 78},
            {"nome": "Marco Rossi", "ruolo": "CEN", "valore": 3.5, "overall": 76},
            {"nome": "Bosko Jankovic", "ruolo": "CEN", "valore": 4.5, "overall": 76},
            {"nome": "Valter Birsa", "ruolo": "CEN", "valore": 4.0, "overall": 75},
            {"nome": "Rodrigo Palacio", "ruolo": "ATT", "valore": 12.5, "overall": 82},
            {"nome": "Alberto Gilardino", "ruolo": "ATT", "valore": 10.0, "overall": 80},
            {"nome": "Ze Eduardo", "ruolo": "ATT", "valore": 4.0, "overall": 74},
        ],
    },
    "Parma": {
        "citta": "Parma",
        "budget_base": 12.0,
        "rosa": [
            {"nome": "Antonio Mirante", "ruolo": "POR", "valore": 5.5, "overall": 78},
            {"nome": "Nicola Pavarini", "ruolo": "POR", "valore": 1.0, "overall": 71},
            {"nome": "Gabriel Paletta", "ruolo": "DIF", "valore": 5.0, "overall": 76},
            {"nome": "Cristian Zaccardo", "ruolo": "DIF", "valore": 4.5, "overall": 76},
            {"nome": "Alessandro Lucarelli", "ruolo": "DIF", "valore": 3.0, "overall": 75},
            {"nome": "Massimo Gobbi", "ruolo": "DIF", "valore": 3.5, "overall": 74},
            {"nome": "Fabiano Santacroce", "ruolo": "DIF", "valore": 3.5, "overall": 74},
            {"nome": "Daniele Galloppa", "ruolo": "CEN", "valore": 5.0, "overall": 76},
            {"nome": "Stefano Morrone", "ruolo": "CEN", "valore": 3.0, "overall": 75},
            {"nome": "Jaime Valdes", "ruolo": "CEN", "valore": 4.5, "overall": 76},
            {"nome": "Francesco Modesto", "ruolo": "CEN", "valore": 3.5, "overall": 74},
            {"nome": "McDonald Mariga", "ruolo": "CEN", "valore": 5.0, "overall": 75},
            {"nome": "Sebastian Giovinco", "ruolo": "ATT", "valore": 13.5, "overall": 82},
            {"nome": "Jonathan Biabiany", "ruolo": "ATT", "valore": 6.5, "overall": 76},
            {"nome": "Sergio Floccari", "ruolo": "ATT", "valore": 5.5, "overall": 76},
        ],
    },
    "Bologna": {
        "citta": "Bologna",
        "budget_base": 10.0,
        "rosa": [
            {"nome": "Jean-Francois Gillet", "ruolo": "POR", "valore": 4.5, "overall": 78},
            {"nome": "Federico Agliardi", "ruolo": "POR", "valore": 1.5, "overall": 72},
            {"nome": "Daniele Portanova", "ruolo": "DIF", "valore": 3.0, "overall": 75},
            {"nome": "Andrea Raggi", "ruolo": "DIF", "valore": 3.5, "overall": 75},
            {"nome": "Archimede Morleo", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Nicolò Cherubin", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Gaston Ramirez", "ruolo": "CEN", "valore": 12.0, "overall": 79},
            {"nome": "Alessandro Diamanti", "ruolo": "CEN", "valore": 6.5, "overall": 78},
            {"nome": "Gaby Mudingayi", "ruolo": "CEN", "valore": 4.0, "overall": 76},
            {"nome": "Diego Perez", "ruolo": "CEN", "valore": 4.0, "overall": 76},
            {"nome": "Panagiotis Kone", "ruolo": "CEN", "valore": 4.5, "overall": 75},
            {"nome": "Saphir Taider", "ruolo": "CEN", "valore": 4.0, "overall": 74},
            {"nome": "Marco Di Vaio", "ruolo": "ATT", "valore": 3.5, "overall": 79},
            {"nome": "Robert Acquafresca", "ruolo": "ATT", "valore": 5.0, "overall": 75},
        ],
    },
    "Cagliari": {
        "citta": "Cagliari",
        "budget_base": 10.0,
        "rosa": [
            {"nome": "Michael Agazzi", "ruolo": "POR", "valore": 4.5, "overall": 76},
            {"nome": "Vlada Avramov", "ruolo": "POR", "valore": 1.0, "overall": 71},
            {"nome": "Davide Astori", "ruolo": "DIF", "valore": 9.5, "overall": 78},
            {"nome": "Michele Canini", "ruolo": "DIF", "valore": 4.5, "overall": 76},
            {"nome": "Alessandro Agostini", "ruolo": "DIF", "valore": 2.5, "overall": 74},
            {"nome": "Francesco Pisano", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Radja Nainggolan", "ruolo": "CEN", "valore": 11.5, "overall": 80},
            {"nome": "Andrea Cossu", "ruolo": "CEN", "valore": 5.0, "overall": 77},
            {"nome": "Daniele Conti", "ruolo": "CEN", "valore": 3.5, "overall": 76},
            {"nome": "Albin Ekdal", "ruolo": "CEN", "valore": 4.5, "overall": 75},
            {"nome": "Davide Biondini", "ruolo": "CEN", "valore": 4.0, "overall": 75},
            {"nome": "Mauricio Pinilla", "ruolo": "ATT", "valore": 6.5, "overall": 77},
            {"nome": "Victor Ibarbo", "ruolo": "ATT", "valore": 6.0, "overall": 76},
            {"nome": "Joaquin Larrivey", "ruolo": "ATT", "valore": 3.5, "overall": 75},
        ],
    },
    "Chievo": {
        "citta": "Verona",
        "budget_base": 9.0,
        "rosa": [
            {"nome": "Stefano Sorrentino", "ruolo": "POR", "valore": 5.0, "overall": 78},
            {"nome": "Lorenzo Squizzi", "ruolo": "POR", "valore": 1.0, "overall": 70},
            {"nome": "Marco Andreolli", "ruolo": "DIF", "valore": 4.0, "overall": 75},
            {"nome": "Bostjan Cesar", "ruolo": "DIF", "valore": 3.0, "overall": 75},
            {"nome": "Nicolas Frey", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Boukary Drame", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Gennaro Sardo", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Michael Bradley", "ruolo": "CEN", "valore": 4.5, "overall": 76},
            {"nome": "Luca Rigoni", "ruolo": "CEN", "valore": 4.0, "overall": 75},
            {"nome": "Perparim Hetemaj", "ruolo": "CEN", "valore": 4.0, "overall": 75},
            {"nome": "Simone Bentivoglio", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Paolo Sammarco", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Sergio Pellissier", "ruolo": "ATT", "valore": 3.5, "overall": 77},
            {"nome": "Alberto Paloschi", "ruolo": "ATT", "valore": 6.5, "overall": 76},
            {"nome": "Cyril Thereau", "ruolo": "ATT", "valore": 4.5, "overall": 75},
        ],
    },
    "Catania": {
        "citta": "Catania",
        "budget_base": 10.0,
        "rosa": [
            {"nome": "Mariano Andujar", "ruolo": "POR", "valore": 5.0, "overall": 77},
            {"nome": "Juan Pablo Carrizo", "ruolo": "POR", "valore": 3.0, "overall": 75},
            {"nome": "Nicolas Spolli", "ruolo": "DIF", "valore": 4.0, "overall": 76},
            {"nome": "Giovanni Marchese", "ruolo": "DIF", "valore": 3.5, "overall": 75},
            {"nome": "Nicola Legrottaglie", "ruolo": "DIF", "valore": 2.5, "overall": 75},
            {"nome": "Giuseppe Bellusci", "ruolo": "DIF", "valore": 3.5, "overall": 74},
            {"nome": "Pablo Alvarez", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Francesco Lodi", "ruolo": "CEN", "valore": 5.5, "overall": 77},
            {"nome": "Sergio Almiron", "ruolo": "CEN", "valore": 4.0, "overall": 76},
            {"nome": "Mariano Izco", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Marco Biagianti", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Adrian Ricchiuti", "ruolo": "CEN", "valore": 2.5, "overall": 74},
            {"nome": "Alejandro Gomez", "ruolo": "ATT", "valore": 7.5, "overall": 78},
            {"nome": "Gonzalo Bergessio", "ruolo": "ATT", "valore": 6.0, "overall": 77},
            {"nome": "Maxi Lopez", "ruolo": "ATT", "valore": 7.0, "overall": 77},
        ],
    },
    "Atalanta": {
        "citta": "Bergamo",
        "budget_base": 9.5,
        "rosa": [
            {"nome": "Andrea Consigli", "ruolo": "POR", "valore": 6.0, "overall": 77},
            {"nome": "Giorgio Frezzolini", "ruolo": "POR", "valore": 1.0, "overall": 71},
            {"nome": "Federico Peluso", "ruolo": "DIF", "valore": 4.5, "overall": 76},
            {"nome": "Thomas Manfredini", "ruolo": "DIF", "valore": 2.5, "overall": 74},
            {"nome": "Stefano Lucchini", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Gianpaolo Bellini", "ruolo": "DIF", "valore": 2.5, "overall": 74},
            {"nome": "Guglielmo Stendardo", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Giacomo Bonaventura", "ruolo": "CEN", "valore": 6.5, "overall": 77},
            {"nome": "Luca Cigarini", "ruolo": "CEN", "valore": 6.0, "overall": 77},
            {"nome": "Maximiliano Moralez", "ruolo": "CEN", "valore": 7.0, "overall": 77},
            {"nome": "Ezequiel Schelotto", "ruolo": "CEN", "valore": 5.5, "overall": 76},
            {"nome": "Carlos Carmona", "ruolo": "CEN", "valore": 4.0, "overall": 75},
            {"nome": "German Denis", "ruolo": "ATT", "valore": 6.5, "overall": 78},
            {"nome": "Manolo Gabbiadini", "ruolo": "ATT", "valore": 5.5, "overall": 75},
            {"nome": "Simone Tiribocchi", "ruolo": "ATT", "valore": 2.5, "overall": 74},
        ],
    },
    "Siena": {
        "citta": "Siena",
        "budget_base": 8.0,
        "rosa": [
            {"nome": "Gianluca Pegolo", "ruolo": "POR", "valore": 3.0, "overall": 75},
            {"nome": "Zeljko Brkic", "ruolo": "POR", "valore": 3.5, "overall": 75},
            {"nome": "Claudio Terzi", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Luca Rossettini", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Cristiano Del Grosso", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Roberto Vitiello", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Gaetano D'Agostino", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Franco Brienza", "ruolo": "CEN", "valore": 3.0, "overall": 75},
            {"nome": "Simone Vergassola", "ruolo": "CEN", "valore": 2.5, "overall": 74},
            {"nome": "Alessandro Gazzi", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Mattia Destro", "ruolo": "ATT", "valore": 6.0, "overall": 76},
            {"nome": "Emanuele Calaio", "ruolo": "ATT", "valore": 4.0, "overall": 75},
            {"nome": "Marcelo Larrondo", "ruolo": "ATT", "valore": 2.5, "overall": 73},
        ],
    },
    "Lecce": {
        "citta": "Lecce",
        "budget_base": 7.0,
        "rosa": [
            {"nome": "Massimiliano Benassi", "ruolo": "POR", "valore": 2.5, "overall": 74},
            {"nome": "Julio Sergio", "ruolo": "POR", "valore": 2.5, "overall": 74},
            {"nome": "Nenad Tomovic", "ruolo": "DIF", "valore": 3.5, "overall": 74},
            {"nome": "Massimo Oddo", "ruolo": "DIF", "valore": 2.0, "overall": 74},
            {"nome": "Andrea Esposito", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Davide Brivio", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Juan Cuadrado", "ruolo": "CEN", "valore": 7.5, "overall": 77},
            {"nome": "Guillermo Giacomazzi", "ruolo": "CEN", "valore": 2.0, "overall": 74},
            {"nome": "Andrea Bertolacci", "ruolo": "CEN", "valore": 4.0, "overall": 74},
            {"nome": "Ruben Olivera", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Luis Muriel", "ruolo": "ATT", "valore": 8.5, "overall": 77},
            {"nome": "David Di Michele", "ruolo": "ATT", "valore": 3.0, "overall": 75},
            {"nome": "Daniele Corvia", "ruolo": "ATT", "valore": 2.5, "overall": 73},
        ],
    },
    "Novara": {
        "citta": "Novara",
        "budget_base": 6.5,
        "rosa": [
            {"nome": "Samir Ujkani", "ruolo": "POR", "valore": 2.5, "overall": 73},
            {"nome": "Alberto Fontana", "ruolo": "POR", "valore": 1.0, "overall": 70},
            {"nome": "Santiago Garcia", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Matteo Centurioni", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Michel Morganella", "ruolo": "DIF", "valore": 2.5, "overall": 72},
            {"nome": "Giuseppe Gemiti", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Marco Rigoni", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Filippo Porcari", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Ivan Radovanovic", "ruolo": "CEN", "valore": 2.5, "overall": 72},
            {"nome": "Andrea Mazzarani", "ruolo": "CEN", "valore": 2.5, "overall": 72},
            {"nome": "Giuseppe Mascara", "ruolo": "ATT", "valore": 3.0, "overall": 74},
            {"nome": "Takayuki Morimoto", "ruolo": "ATT", "valore": 3.0, "overall": 73},
            {"nome": "Riccardo Meggiorini", "ruolo": "ATT", "valore": 2.5, "overall": 73},
        ],
    },
    "Cesena": {
        "citta": "Cesena",
        "budget_base": 6.5,
        "rosa": [
            {"nome": "Francesco Antonioli", "ruolo": "POR", "valore": 1.5, "overall": 73},
            {"nome": "Nicola Ravaglia", "ruolo": "POR", "valore": 1.0, "overall": 70},
            {"nome": "Steve von Bergen", "ruolo": "DIF", "valore": 3.5, "overall": 74},
            {"nome": "Gianluca Comotto", "ruolo": "DIF", "valore": 2.0, "overall": 73},
            {"nome": "Maurizio Lauro", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Guillermo Rodriguez", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Antonio Candreva", "ruolo": "CEN", "valore": 6.5, "overall": 77},
            {"nome": "Marco Parolo", "ruolo": "CEN", "valore": 5.5, "overall": 76},
            {"nome": "Roberto Guana", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Giuseppe Colucci", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Adrian Mutu", "ruolo": "ATT", "valore": 4.5, "overall": 77},
            {"nome": "Vincenzo Iaquinta", "ruolo": "ATT", "valore": 4.0, "overall": 76},
            {"nome": "Eder", "ruolo": "ATT", "valore": 5.0, "overall": 75},
        ],
    },
}

SERIE_B_2011_12 = {
    "Torino": {
        "citta": "Torino",
        "budget_base": 11.0,
        "rosa": [
            {"nome": "Ferdinando Coppola", "ruolo": "POR", "valore": 2.5, "overall": 75},
            {"nome": "Francesco Benussi", "ruolo": "POR", "valore": 1.5, "overall": 72},
            {"nome": "Angelo Ogbonna", "ruolo": "DIF", "valore": 11.0, "overall": 80},
            {"nome": "Kamil Glik", "ruolo": "DIF", "valore": 5.5, "overall": 77},
            {"nome": "Matteo Darmian", "ruolo": "DIF", "valore": 4.5, "overall": 75},
            {"nome": "Danilo D'Ambrosio", "ruolo": "DIF", "valore": 4.0, "overall": 75},
            {"nome": "Valerio Di Cesare", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Giuseppe Vives", "ruolo": "CEN", "valore": 3.0, "overall": 75},
            {"nome": "Alessandro Sgrigna", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Migjen Basha", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Simone Verdi", "ruolo": "CEN", "valore": 3.5, "overall": 74},
            {"nome": "Alen Stevanovic", "ruolo": "CEN", "valore": 3.0, "overall": 73},
            {"nome": "Rolando Bianchi", "ruolo": "ATT", "valore": 5.0, "overall": 77},
            {"nome": "Mirco Antenucci", "ruolo": "ATT", "valore": 4.5, "overall": 76},
            {"nome": "Riccardo Meggiorini", "ruolo": "ATT", "valore": 3.5, "overall": 74},
        ],
    },
    "Sampdoria": {
        "citta": "Genova",
        "budget_base": 10.5,
        "rosa": [
            {"nome": "Sergio Romero", "ruolo": "POR", "valore": 7.5, "overall": 79},
            {"nome": "Angelo Da Costa", "ruolo": "POR", "valore": 1.5, "overall": 72},
            {"nome": "Daniele Gastaldello", "ruolo": "DIF", "valore": 4.5, "overall": 76},
            {"nome": "Gaetano Berardi", "ruolo": "DIF", "valore": 3.0, "overall": 75},
            {"nome": "Andrea Costa", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Jonathan Rossini", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Andrea Rispoli", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Angelo Palombo", "ruolo": "CEN", "valore": 6.5, "overall": 78},
            {"nome": "Pedro Obiang", "ruolo": "CEN", "valore": 5.0, "overall": 76},
            {"nome": "Roberto Soriano", "ruolo": "CEN", "valore": 4.0, "overall": 74},
            {"nome": "Gianni Munari", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Pasquale Foggia", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Nicola Pozzi", "ruolo": "ATT", "valore": 4.5, "overall": 76},
            {"nome": "Massimo Maccarone", "ruolo": "ATT", "valore": 3.5, "overall": 75},
            {"nome": "Graziano Pelle", "ruolo": "ATT", "valore": 4.0, "overall": 75},
        ],
    },
    "Pescara": {
        "citta": "Pescara",
        "budget_base": 9.0,
        "rosa": [
            {"nome": "Mattia Perin", "ruolo": "POR", "valore": 6.5, "overall": 77},
            {"nome": "Luca Anania", "ruolo": "POR", "valore": 1.0, "overall": 70},
            {"nome": "Marco Capuano", "ruolo": "DIF", "valore": 3.5, "overall": 75},
            {"nome": "Simone Romagnoli", "ruolo": "DIF", "valore": 3.0, "overall": 74},
            {"nome": "Antonio Balzano", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Damiano Zanon", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Marco Verratti", "ruolo": "CEN", "valore": 8.0, "overall": 78},
            {"nome": "Emmanuel Cascione", "ruolo": "CEN", "valore": 3.0, "overall": 75},
            {"nome": "Moussa Kone", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Danilo Soddimo", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Romulo Togni", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Lorenzo Insigne", "ruolo": "ATT", "valore": 7.5, "overall": 78},
            {"nome": "Ciro Immobile", "ruolo": "ATT", "valore": 7.0, "overall": 78},
            {"nome": "Marco Sansovini", "ruolo": "ATT", "valore": 3.0, "overall": 74},
        ],
    },
    "Verona": {
        "citta": "Verona",
        "budget_base": 8.0,
        "rosa": [
            {"nome": "Rafael", "ruolo": "POR", "valore": 2.5, "overall": 74},
            {"nome": "Nicolò Nicolas", "ruolo": "POR", "valore": 1.0, "overall": 70},
            {"nome": "Vangelis Moras", "ruolo": "DIF", "valore": 3.0, "overall": 75},
            {"nome": "Domenico Maietta", "ruolo": "DIF", "valore": 2.5, "overall": 74},
            {"nome": "Matteo Abbate", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Simone Scaglia", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Jorginho", "ruolo": "CEN", "valore": 6.0, "overall": 77},
            {"nome": "Emil Hallfredsson", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Panagiotis Tachtsidis", "ruolo": "CEN", "valore": 3.5, "overall": 74},
            {"nome": "Gennaro Esposito", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Juanito Gomez", "ruolo": "ATT", "valore": 4.0, "overall": 76},
            {"nome": "Saša Bjelanovic", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Matteo Ferrari", "ruolo": "ATT", "valore": 2.5, "overall": 73},
        ],
    },
    "Padova": {
        "citta": "Padova",
        "budget_base": 7.5,
        "rosa": [
            {"nome": "Alessandro Iacobucci", "ruolo": "POR", "valore": 2.0, "overall": 73},
            {"nome": "Mattia Perin", "ruolo": "POR", "valore": 2.0, "overall": 72},
            {"nome": "Trevor Trevisan", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Elia Legati", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Francesco Renzetti", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Michele Franco", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Alessandro Cuffa", "ruolo": "CEN", "valore": 2.5, "overall": 74},
            {"nome": "Matias Italiano", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Vincenzo Italiano", "ruolo": "CEN", "valore": 2.5, "overall": 74},
            {"nome": "Omar Milanetto", "ruolo": "CEN", "valore": 2.0, "overall": 73},
            {"nome": "Daniele Cacia", "ruolo": "ATT", "valore": 3.5, "overall": 75},
            {"nome": "Aniello Cutolo", "ruolo": "ATT", "valore": 3.0, "overall": 74},
            {"nome": "Linus Hallenius", "ruolo": "ATT", "valore": 2.5, "overall": 72},
        ],
    },
    "Brescia": {
        "citta": "Brescia",
        "budget_base": 7.5,
        "rosa": [
            {"nome": "Michele Arcari", "ruolo": "POR", "valore": 2.0, "overall": 73},
            {"nome": "Nicola Leali", "ruolo": "POR", "valore": 3.5, "overall": 73},
            {"nome": "Bartosz Salamon", "ruolo": "DIF", "valore": 4.0, "overall": 75},
            {"nome": "Marco Zambelli", "ruolo": "DIF", "valore": 2.5, "overall": 74},
            {"nome": "Daniele De Maio", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Fabio Daprela", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Omar El Kaddouri", "ruolo": "CEN", "valore": 4.5, "overall": 75},
            {"nome": "Adam Vass", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Antonio Filippini", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Alessio Budel", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Jonathas", "ruolo": "ATT", "valore": 3.5, "overall": 75},
            {"nome": "Juan Antonio", "ruolo": "ATT", "valore": 3.0, "overall": 74},
            {"nome": "Andrea Caracciolo", "ruolo": "ATT", "valore": 3.0, "overall": 74},
        ],
    },
    "Varese": {
        "citta": "Varese",
        "budget_base": 7.0,
        "rosa": [
            {"nome": "Walter Bressan", "ruolo": "POR", "valore": 2.0, "overall": 73},
            {"nome": "Mathieu Moreau", "ruolo": "POR", "valore": 1.0, "overall": 70},
            {"nome": "Marco Pisano", "ruolo": "DIF", "valore": 2.0, "overall": 73},
            {"nome": "Emanuele Troest", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Fabrizio Grillo", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Raffaele Pucino", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Gianpietro Zecchin", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Filipe Gomes", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Jasmin Kurtic", "ruolo": "CEN", "valore": 3.5, "overall": 74},
            {"nome": "Daniele Corti", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Giulio Ebagua", "ruolo": "ATT", "valore": 3.0, "overall": 74},
            {"nome": "Neto Pereira", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Giuseppe De Luca", "ruolo": "ATT", "valore": 3.0, "overall": 73},
        ],
    },
    "Reggina": {
        "citta": "Reggio Calabria",
        "budget_base": 7.0,
        "rosa": [
            {"nome": "Pietro Marino", "ruolo": "POR", "valore": 2.0, "overall": 72},
            {"nome": "Christian Puggioni", "ruolo": "POR", "valore": 2.0, "overall": 72},
            {"nome": "Bruno Cirillo", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Daniel Adejo", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Andrea Rizzato", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Maurizio Cosenza", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Nicolas Viola", "ruolo": "CEN", "valore": 3.0, "overall": 74},
            {"nome": "Simone Missiroli", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Antonino Barilla", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Matteo Castiglia", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Emiliano Bonazzoli", "ruolo": "ATT", "valore": 2.5, "overall": 74},
            {"nome": "Fabio Ceravolo", "ruolo": "ATT", "valore": 3.0, "overall": 74},
            {"nome": "Alessio Campagnacci", "ruolo": "ATT", "valore": 2.0, "overall": 72},
        ],
    },
    "AlbinoLeffe": {
        "citta": "Albino e Leffe",
        "budget_base": 5.0,
        "rosa": [
            {"nome": "Paolo Branduani", "ruolo": "POR", "valore": 1.2, "overall": 70},
            {"nome": "Tomasz Kusak", "ruolo": "POR", "valore": 1.0, "overall": 69},
            {"nome": "Matteo Piccinni", "ruolo": "DIF", "valore": 1.5, "overall": 71},
            {"nome": "Gianluca Lebran", "ruolo": "DIF", "valore": 1.5, "overall": 71},
            {"nome": "Matteo Maino", "ruolo": "DIF", "valore": 1.2, "overall": 70},
            {"nome": "Nicola Foglio", "ruolo": "DIF", "valore": 1.2, "overall": 70},
            {"nome": "Mirco Poloni", "ruolo": "CEN", "valore": 1.5, "overall": 71},
            {"nome": "Marco Bombardini", "ruolo": "CEN", "valore": 1.5, "overall": 71},
            {"nome": "Daniele Girardi", "ruolo": "CEN", "valore": 1.5, "overall": 71},
            {"nome": "Mattia Valoti", "ruolo": "CEN", "valore": 2.0, "overall": 71},
            {"nome": "Karamoko Cisse", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Francesco Ruopolo", "ruolo": "ATT", "valore": 2.0, "overall": 72},
            {"nome": "Cristiano Torri", "ruolo": "ATT", "valore": 1.5, "overall": 70},
        ],
    },
    "Ascoli": {
        "citta": "Ascoli Piceno",
        "budget_base": 5.5,
        "rosa": [
            {"nome": "Eduardo Maurantonio", "ruolo": "POR", "valore": 1.5, "overall": 71},
            {"nome": "Matteo Vaccarezza", "ruolo": "POR", "valore": 1.0, "overall": 69},
            {"nome": "Vasco Faisca", "ruolo": "DIF", "valore": 1.8, "overall": 72},
            {"nome": "Filippo Peccarisi", "ruolo": "DIF", "valore": 1.8, "overall": 72},
            {"nome": "Mattia Pasqualini", "ruolo": "DIF", "valore": 1.5, "overall": 71},
            {"nome": "Riccardo Brosco", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Luigi Giorgi", "ruolo": "CEN", "valore": 2.2, "overall": 73},
            {"nome": "Andrea Di Donato", "ruolo": "CEN", "valore": 1.5, "overall": 71},
            {"nome": "Marco Loviso", "ruolo": "CEN", "valore": 1.8, "overall": 72},
            {"nome": "Simone Vitale", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Papa Waigo", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Daniele Cacia", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Matteo Ardemagni", "ruolo": "ATT", "valore": 2.0, "overall": 72},
        ],
    },
    "Bari": {
        "citta": "Bari",
        "budget_base": 7.5,
        "rosa": [
            {"nome": "Eugenio Lamanna", "ruolo": "POR", "valore": 2.5, "overall": 74},
            {"nome": "Marco Calderoni", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Andrea Masiello", "ruolo": "DIF", "valore": 2.5, "overall": 74},
            {"nome": "Massimo Borghese", "ruolo": "DIF", "valore": 1.8, "overall": 72},
            {"nome": "Claudio Terzi", "ruolo": "DIF", "valore": 2.2, "overall": 73},
            {"nome": "Daniele Sciaudone", "ruolo": "CEN", "valore": 2.5, "overall": 74},
            {"nome": "Cristian Galano", "ruolo": "CEN", "valore": 2.8, "overall": 74},
            {"nome": "Francesco Donati", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Marco Crimi", "ruolo": "CEN", "valore": 2.2, "overall": 72},
            {"nome": "Francesco Caputo", "ruolo": "ATT", "valore": 3.5, "overall": 75},
            {"nome": "Diego De Ascentis", "ruolo": "ATT", "valore": 2.0, "overall": 72},
            {"nome": "Nicola Bellomo", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Alessandro Marotta", "ruolo": "ATT", "valore": 2.2, "overall": 72},
        ],
    },
    "Cittadella": {
        "citta": "Cittadella",
        "budget_base": 5.5,
        "rosa": [
            {"nome": "Alex Cordaz", "ruolo": "POR", "valore": 1.8, "overall": 72},
            {"nome": "Pierluigi Pierobon", "ruolo": "POR", "valore": 1.0, "overall": 69},
            {"nome": "Cristiano Biraghi", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Andrea Gasbarro", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Marco Pellizzer", "ruolo": "DIF", "valore": 1.8, "overall": 72},
            {"nome": "Alessandro De Leidi", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Davide Di Gennaro", "ruolo": "CEN", "valore": 2.8, "overall": 74},
            {"nome": "Manuel Iori", "ruolo": "CEN", "valore": 2.2, "overall": 73},
            {"nome": "Nicola Busellato", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Lorenzo Schiavon", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Matteo Di Carmine", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Riccardo Boscolo", "ruolo": "ATT", "valore": 1.8, "overall": 71},
            {"nome": "Andrea Bruschi", "ruolo": "ATT", "valore": 1.5, "overall": 70},
        ],
    },
    "Crotone": {
        "citta": "Crotone",
        "budget_base": 5.5,
        "rosa": [
            {"nome": "Alfred Gomis", "ruolo": "POR", "valore": 1.8, "overall": 71},
            {"nome": "Pietro De Giorgio", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Caetano Prosperi Calil", "ruolo": "ATT", "valore": 2.5, "overall": 74},
            {"nome": "Matteo Gabionetta", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Claudio Toti", "ruolo": "DIF", "valore": 1.5, "overall": 71},
            {"nome": "Luigi Migliore", "ruolo": "DIF", "valore": 1.5, "overall": 71},
            {"nome": "Marco Cosenza", "ruolo": "DIF", "valore": 1.8, "overall": 72},
            {"nome": "Antonio Galardo", "ruolo": "CEN", "valore": 1.8, "overall": 72},
            {"nome": "Alessandro Florenzi", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Daniele Vantaggiato", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Giuseppe Torromino", "ruolo": "ATT", "valore": 1.8, "overall": 71},
            {"nome": "Nicolò Fazzi", "ruolo": "DIF", "valore": 1.5, "overall": 70},
            {"nome": "Matteo Loviso", "ruolo": "CEN", "valore": 1.8, "overall": 71},
        ],
    },
    "Empoli": {
        "citta": "Empoli",
        "budget_base": 6.5,
        "rosa": [
            {"nome": "Davide Bassi", "ruolo": "POR", "valore": 1.8, "overall": 72},
            {"nome": "Alberto Pelagotti", "ruolo": "POR", "valore": 1.2, "overall": 70},
            {"nome": "Lorenzo Tonelli", "ruolo": "DIF", "valore": 2.8, "overall": 74},
            {"nome": "Vincent Laurini", "ruolo": "DIF", "valore": 2.2, "overall": 73},
            {"nome": "Mario Rui", "ruolo": "DIF", "valore": 2.5, "overall": 73},
            {"nome": "Simone Pinna", "ruolo": "DIF", "valore": 1.5, "overall": 70},
            {"nome": "Mirko Valdifiori", "ruolo": "CEN", "valore": 2.8, "overall": 74},
            {"nome": "Daniele Croce", "ruolo": "CEN", "valore": 2.2, "overall": 73},
            {"nome": "Ignazio Cesaretti", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Francesco Tavano", "ruolo": "ATT", "valore": 3.5, "overall": 76},
            {"nome": "Massimo Maccarone", "ruolo": "ATT", "valore": 3.0, "overall": 75},
            {"nome": "Levan Mchedlidze", "ruolo": "ATT", "valore": 2.2, "overall": 72},
            {"nome": "Riccardo Saponara", "ruolo": "CEN", "valore": 3.2, "overall": 74},
        ],
    },
    "Grosseto": {
        "citta": "Grosseto",
        "budget_base": 5.5,
        "rosa": [
            {"nome": "Francesco Narciso", "ruolo": "POR", "valore": 1.5, "overall": 71},
            {"nome": "Marco Turati", "ruolo": "DIF", "valore": 1.8, "overall": 72},
            {"nome": "Simone Farelli", "ruolo": "POR", "valore": 1.2, "overall": 70},
            {"nome": "Marco Frediani", "ruolo": "DIF", "valore": 1.5, "overall": 71},
            {"nome": "Alessandro Budel", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Simone Mancini", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Thomas Pichlmann", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Ferdinando Sforzini", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Mauricio Caridi", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Gianluca Sansone", "ruolo": "ATT", "valore": 2.8, "overall": 74},
            {"nome": "Federico Gerardi", "ruolo": "ATT", "valore": 1.8, "overall": 71},
            {"nome": "Filippo Carobbio", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Matteo Contini", "ruolo": "DIF", "valore": 2.0, "overall": 72},
        ],
    },
    "Gubbio": {
        "citta": "Gubbio",
        "budget_base": 4.8,
        "rosa": [
            {"nome": "Raffaele Farina", "ruolo": "POR", "valore": 1.2, "overall": 70},
            {"nome": "Simone Donadel", "ruolo": "POR", "valore": 1.0, "overall": 69},
            {"nome": "Lorenzo Briganti", "ruolo": "DIF", "valore": 1.5, "overall": 70},
            {"nome": "Giovanni Bartolucci", "ruolo": "DIF", "valore": 1.5, "overall": 71},
            {"nome": "Alessandro Borgese", "ruolo": "DIF", "valore": 1.5, "overall": 70},
            {"nome": "Daniele Bazzoffia", "ruolo": "CEN", "valore": 1.5, "overall": 70},
            {"nome": "Giacomo Benedetti", "ruolo": "CEN", "valore": 1.5, "overall": 70},
            {"nome": "Alessio Manzoni", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Gianluca Litteri", "ruolo": "ATT", "valore": 2.2, "overall": 72},
            {"nome": "Daniele Ragatzu", "ruolo": "ATT", "valore": 2.0, "overall": 72},
            {"nome": "Roberto Bacchi", "ruolo": "ATT", "valore": 1.5, "overall": 70},
            {"nome": "Matteo Rinaldi", "ruolo": "DIF", "valore": 1.2, "overall": 69},
            {"nome": "Mattia Graffiedi", "ruolo": "ATT", "valore": 1.8, "overall": 71},
        ],
    },
    "Juve Stabia": {
        "citta": "Castellammare di Stabia",
        "budget_base": 6.0,
        "rosa": [
            {"nome": "Danilo Russo", "ruolo": "POR", "valore": 1.5, "overall": 71},
            {"nome": "Simone Colombi", "ruolo": "POR", "valore": 1.8, "overall": 72},
            {"nome": "Stefano Dicuonzo", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Fabio Maicol", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Luigi Scognamiglio", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Davide Zoboli", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Ernesto Baldini", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Luca Nocerino", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Marco Sau", "ruolo": "ATT", "valore": 3.5, "overall": 76},
            {"nome": "Giorgio Corona", "ruolo": "ATT", "valore": 2.0, "overall": 72},
            {"nome": "Matteo Scozzarella", "ruolo": "CEN", "valore": 2.2, "overall": 73},
            {"nome": "Danilo Alessandro", "ruolo": "ATT", "valore": 2.0, "overall": 72},
            {"nome": "Antonio Mezavilla", "ruolo": "CEN", "valore": 1.8, "overall": 71},
        ],
    },
    "Livorno": {
        "citta": "Livorno",
        "budget_base": 6.5,
        "rosa": [
            {"nome": "Vincenzo Fiorillo", "ruolo": "POR", "valore": 2.2, "overall": 73},
            {"nome": "Luca Mazzoni", "ruolo": "POR", "valore": 1.5, "overall": 71},
            {"nome": "Emerson", "ruolo": "DIF", "valore": 2.2, "overall": 73},
            {"nome": "Andrea Migliorini", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Davide Bernardini", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Andrea Luci", "ruolo": "CEN", "valore": 2.2, "overall": 73},
            {"nome": "Matteo Schiavone", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Federico Dionisi", "ruolo": "ATT", "valore": 3.0, "overall": 75},
            {"nome": "Paulinho", "ruolo": "ATT", "valore": 3.2, "overall": 75},
            {"nome": "Francesco Volpe", "ruolo": "ATT", "valore": 2.0, "overall": 72},
            {"nome": "Alessandro Lambrughi", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Mirko Bigazzi", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Daniele Belingheri", "ruolo": "CEN", "valore": 2.0, "overall": 72},
        ],
    },
    "Modena": {
        "citta": "Modena",
        "budget_base": 5.8,
        "rosa": [
            {"nome": "Nicola Caglioni", "ruolo": "POR", "valore": 1.5, "overall": 71},
            {"nome": "Simone Guardalben", "ruolo": "POR", "valore": 1.2, "overall": 70},
            {"nome": "Riccardo Allegretti", "ruolo": "CEN", "valore": 2.2, "overall": 73},
            {"nome": "Marco Cellini", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Simone Pasa", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Andrea Carini", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Mattia Caroppo", "ruolo": "DIF", "valore": 1.5, "overall": 70},
            {"nome": "Lorenzo Carotti", "ruolo": "CEN", "valore": 1.8, "overall": 72},
            {"nome": "Daniele Bianco", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Gregoire Defrel", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Diego Fabbrini", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Simone Gozzi", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Davide Luppi", "ruolo": "ATT", "valore": 2.0, "overall": 72},
        ],
    },
    "Nocerina": {
        "citta": "Nocera Inferiore",
        "budget_base": 5.0,
        "rosa": [
            {"nome": "Pierluigi Gori", "ruolo": "POR", "valore": 1.5, "overall": 71},
            {"nome": "Luigi Castaldo", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Diego Farias", "ruolo": "ATT", "valore": 2.8, "overall": 74},
            {"nome": "Bruno Bolzoni", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Daniele De Martino", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Simone Di Maio", "ruolo": "DIF", "valore": 1.5, "overall": 70},
            {"nome": "Matteo Negro", "ruolo": "DIF", "valore": 1.5, "overall": 70},
            {"nome": "Andrea Catellani", "ruolo": "ATT", "valore": 2.2, "overall": 72},
            {"nome": "Gaetano Masucci", "ruolo": "ATT", "valore": 2.0, "overall": 72},
            {"nome": "Francesco Russo", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Emanuele Bracaletti", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Marco Chiosa", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Giovanni Cavallaro", "ruolo": "ATT", "valore": 1.8, "overall": 71},
        ],
    },
    "Sassuolo": {
        "citta": "Sassuolo",
        "budget_base": 7.5,
        "rosa": [
            {"nome": "Alberto Pomini", "ruolo": "POR", "valore": 2.0, "overall": 73},
            {"nome": "Francesco Acerbi", "ruolo": "DIF", "valore": 3.5, "overall": 75},
            {"nome": "Paolo Bianco", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Simone Missiroli", "ruolo": "CEN", "valore": 3.5, "overall": 75},
            {"nome": "Francesco Magnanelli", "ruolo": "CEN", "valore": 2.5, "overall": 74},
            {"nome": "Karim Laribi", "ruolo": "CEN", "valore": 2.5, "overall": 73},
            {"nome": "Richmond Boakye", "ruolo": "ATT", "valore": 3.5, "overall": 75},
            {"nome": "Salvatore Bruno", "ruolo": "ATT", "valore": 2.5, "overall": 73},
            {"nome": "Gianluca Sansone", "ruolo": "ATT", "valore": 2.8, "overall": 74},
            {"nome": "Alessandro Longhi", "ruolo": "DIF", "valore": 2.2, "overall": 73},
            {"nome": "Marlon", "ruolo": "DIF", "valore": 2.0, "overall": 72},
            {"nome": "Matteo Mansueti", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Filippo Falco", "ruolo": "ATT", "valore": 2.2, "overall": 72},
        ],
    },
    "Vicenza": {
        "citta": "Vicenza",
        "budget_base": 5.5,
        "rosa": [
            {"nome": "Alberto Frison", "ruolo": "POR", "valore": 1.8, "overall": 72},
            {"nome": "Elvis Abbruscato", "ruolo": "ATT", "valore": 2.5, "overall": 74},
            {"nome": "Alessandro Paolucci", "ruolo": "CEN", "valore": 2.2, "overall": 73},
            {"nome": "Matteo Gavazzi", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Simone Soligo", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Marco Martinelli", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Andrea Bovo", "ruolo": "DIF", "valore": 1.8, "overall": 72},
            {"nome": "Stefano Giacomelli", "ruolo": "ATT", "valore": 2.2, "overall": 73},
            {"nome": "Mattia Mustacchio", "ruolo": "ATT", "valore": 2.2, "overall": 72},
            {"nome": "Matteo Tonucci", "ruolo": "DIF", "valore": 1.8, "overall": 71},
            {"nome": "Riccardo Allegretti", "ruolo": "CEN", "valore": 2.0, "overall": 72},
            {"nome": "Filippo Boniperti", "ruolo": "CEN", "valore": 1.8, "overall": 71},
            {"nome": "Alessandro Maiorano", "ruolo": "DIF", "valore": 1.5, "overall": 70},
        ],
    },
}

EXTRA_MARKET_PLAYERS = [
    {"nome": "Lionel Messi", "ruolo": "ATT", "valore": 45.0, "overall": 94, "club": "Barcellona / Estero"},
    {"nome": "Cristiano Ronaldo", "ruolo": "ATT", "valore": 44.0, "overall": 93, "club": "Real Madrid / Estero"},
    {"nome": "Manuel Neuer", "ruolo": "POR", "valore": 28.0, "overall": 89, "club": "Bayern Monaco / Estero"},
    {"nome": "Sergio Ramos", "ruolo": "DIF", "valore": 30.0, "overall": 89, "club": "Real Madrid / Estero"},
    {"nome": "Neymar", "ruolo": "ATT", "valore": 36.0, "overall": 88, "club": "Santos / Estero"},
    {"nome": "Paul Pogba", "ruolo": "CEN", "valore": 22.0, "overall": 86, "club": "Manchester Utd / Estero"},
    {"nome": "Mario Balotelli", "ruolo": "ATT", "valore": 24.0, "overall": 86, "club": "Manchester City / Estero"},
    {"nome": "Angel Di Maria", "ruolo": "ATT", "valore": 24.0, "overall": 85, "club": "Real Madrid / Estero"},
    {"nome": "Xavi Hernandez", "ruolo": "CEN", "valore": 32.0, "overall": 91, "club": "Barcellona / Estero"},
    {"nome": "Andres Iniesta", "ruolo": "CEN", "valore": 33.0, "overall": 90, "club": "Barcellona / Estero"},
    {"nome": "Luka Modric", "ruolo": "CEN", "valore": 28.0, "overall": 88, "club": "Tottenham / Estero"},
    {"nome": "Robin van Persie", "ruolo": "ATT", "valore": 31.0, "overall": 89, "club": "Arsenal / Estero"},
    {"nome": "Carles Puyol", "ruolo": "DIF", "valore": 18.0, "overall": 87, "club": "Barcellona / Estero"},
    {"nome": "Philipp Lahm", "ruolo": "DIF", "valore": 27.0, "overall": 88, "club": "Bayern Monaco / Estero"},
    {"nome": "Bastian Schweinsteiger", "ruolo": "CEN", "valore": 26.0, "overall": 87, "club": "Bayern Monaco / Estero"},
    {"nome": "Yaya Toure", "ruolo": "CEN", "valore": 27.0, "overall": 87, "club": "Manchester City / Estero"},
    {"nome": "Edin Dzeko", "ruolo": "ATT", "valore": 22.0, "overall": 85, "club": "Manchester City / Estero"},
    {"nome": "Mesut Ozil", "ruolo": "CEN", "valore": 26.0, "overall": 86, "club": "Real Madrid / Estero"},
    {"nome": "Sergio Aguero", "ruolo": "ATT", "valore": 29.0, "overall": 86, "club": "Manchester City / Estero"},
    {"nome": "Radamel Falcao", "ruolo": "ATT", "valore": 25.0, "overall": 85, "club": "Atletico Madrid / Estero"},
    {"nome": "Vincent Kompany", "ruolo": "DIF", "valore": 21.0, "overall": 85, "club": "Manchester City / Estero"},
    {"nome": "Gareth Bale", "ruolo": "CEN", "valore": 25.0, "overall": 85, "club": "Tottenham / Estero"},
    {"nome": "Thibaut Courtois", "ruolo": "POR", "valore": 14.0, "overall": 81, "club": "Atletico Madrid / Estero"},
    {"nome": "Eden Hazard", "ruolo": "CEN", "valore": 24.0, "overall": 84, "club": "Lille / Estero"},
    {"nome": "Marco Reus", "ruolo": "CEN", "valore": 21.0, "overall": 83, "club": "Borussia M'gladbach / Estero"},
]


def get_team_roster(team_name: str) -> list:
    if team_name in SERIE_A_2011_12:
        return SERIE_A_2011_12[team_name]["rosa"]
    if team_name in SERIE_B_2011_12:
        return SERIE_B_2011_12[team_name]["rosa"]
    return []


def build_full_market_catalog() -> list:
    catalog = []
    seen = set()
    for p in EXTRA_MARKET_PLAYERS:
        if p["nome"] not in seen:
            seen.add(p["nome"])
            catalog.append(dict(p))
    for pool_dict in (SERIE_A_2011_12, SERIE_B_2011_12):
        for team_name, info in pool_dict.items():
            for p in info["rosa"]:
                if p["nome"] not in seen:
                    seen.add(p["nome"])
                    item = dict(p)
                    item["club"] = team_name
                    catalog.append(item)
    catalog.sort(key=lambda x: (-x["overall"], -x["valore"], x["nome"]))
    return catalog


FULL_MARKET_CATALOG = build_full_market_catalog()

DIFFICULTY_MULTIPLIERS = {
    "facile": {"budget_factor": 1.35, "ai_bonus": -2.5, "label": "Facile"},
    "medio": {"budget_factor": 1.0, "ai_bonus": 0.0, "label": "Medio"},
    "difficile": {"budget_factor": 0.72, "ai_bonus": 2.5, "label": "Difficile"},
}


def default_zone_for_role(ruolo: str) -> str:
    if ruolo == "POR":
        return "POR"
    if ruolo == "DIF":
        return "DC"
    if ruolo == "CEN":
        return "CEN"
    return "ATT"


def pick_balanced_starters(rosa: list) -> set:
    sorted_by_ovr = sorted(rosa, key=lambda x: x["overall"], reverse=True)
    selected = []
    targets = {"POR": 1, "DIF": 4, "CEN": 4, "ATT": 2}
    for role, count in targets.items():
        role_players = [p for p in sorted_by_ovr if p["ruolo"] == role]
        selected.extend(role_players[:count])
    chosen_names = {p["nome"] for p in selected}
    for p in sorted_by_ovr:
        if len(chosen_names) >= 11:
            break
        chosen_names.add(p["nome"])
    return chosen_names


def init_db():
    db = get_db()
    if db.is_pg:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS careers (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                career_name TEXT NOT NULL,
                team_name TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                season_label TEXT NOT NULL,
                finestra_mercato TEXT NOT NULL,
                budget_mln REAL NOT NULL,
                points INTEGER DEFAULT 0,
                played INTEGER DEFAULT 0,
                won INTEGER DEFAULT 0,
                drawn INTEGER DEFAULT 0,
                lost INTEGER DEFAULT 0,
                goals_for INTEGER DEFAULT 0,
                goals_against INTEGER DEFAULT 0,
                squad_json TEXT NOT NULL,
                standings_json TEXT,
                serie_b_standings_json TEXT,
                last_match_json TEXT,
                formation TEXT DEFAULT '4-4-2',
                morale TEXT DEFAULT 'Carico',
                calendar_json TEXT,
                history_json TEXT,
                trophy_cabinet_json TEXT,
                scorers_json TEXT,
                form_json TEXT,
                cup_status TEXT DEFAULT 'In corsa',
                cup_bracket_json TEXT,
                supercoppa_json TEXT,
                league_injuries_json TEXT,
                last_train_matchday INTEGER DEFAULT -5,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        for col_name, col_def in [
            ("cup_bracket_json", "TEXT"),
            ("supercoppa_json", "TEXT"),
            ("league_injuries_json", "TEXT"),
            ("serie_b_standings_json", "TEXT"),
            ("trophy_cabinet_json", "TEXT"),
        ]:
            db.execute(f"ALTER TABLE careers ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
    else:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS careers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                career_name TEXT NOT NULL,
                team_name TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                season_label TEXT NOT NULL,
                finestra_mercato TEXT NOT NULL,
                budget_mln REAL NOT NULL,
                points INTEGER DEFAULT 0,
                played INTEGER DEFAULT 0,
                won INTEGER DEFAULT 0,
                drawn INTEGER DEFAULT 0,
                lost INTEGER DEFAULT 0,
                goals_for INTEGER DEFAULT 0,
                goals_against INTEGER DEFAULT 0,
                squad_json TEXT NOT NULL,
                standings_json TEXT,
                serie_b_standings_json TEXT,
                last_match_json TEXT,
                formation TEXT DEFAULT '4-4-2',
                morale TEXT DEFAULT 'Carico',
                calendar_json TEXT,
                history_json TEXT,
                trophy_cabinet_json TEXT,
                scorers_json TEXT,
                form_json TEXT,
                cup_status TEXT DEFAULT 'In corsa',
                cup_bracket_json TEXT,
                supercoppa_json TEXT,
                league_injuries_json TEXT,
                last_train_matchday INTEGER DEFAULT -5,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
            """
        )
        cols = [r["name"] for r in db.execute("PRAGMA table_info(careers)").fetchall()]
        for col_name, col_def in [
            ("standings_json", "TEXT"),
            ("serie_b_standings_json", "TEXT"),
            ("last_match_json", "TEXT"),
            ("formation", "TEXT DEFAULT '4-4-2'"),
            ("morale", "TEXT DEFAULT 'Carico'"),
            ("calendar_json", "TEXT"),
            ("history_json", "TEXT"),
            ("trophy_cabinet_json", "TEXT"),
            ("scorers_json", "TEXT"),
            ("form_json", "TEXT"),
            ("cup_status", "TEXT DEFAULT 'In corsa'"),
            ("cup_bracket_json", "TEXT"),
            ("supercoppa_json", "TEXT"),
            ("league_injuries_json", "TEXT"),
            ("last_train_matchday", "INTEGER DEFAULT -5"),
        ]:
            if col_name not in cols:
                db.execute(f"ALTER TABLE careers ADD COLUMN {col_name} {col_def}")
    db.commit()
    db.close()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, digest = stored_hash.split("$", 1)
        check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
        return hmac.compare_digest(digest, check)
    except ValueError:
        return False


def get_primary_user():
    db = get_db()
    user = db.execute("SELECT id, username FROM users ORDER BY id ASC LIMIT 1").fetchone()
    db.close()
    return dict(user) if user else None


def current_user():
    uid = session.get("user_id")
    if uid:
        db = get_db()
        user = db.execute("SELECT id, username FROM users WHERE id = ?", (uid,)).fetchone()
        db.close()
        if user:
            return dict(user)
        session.pop("user_id", None)

    if session.get("signed_out"):
        return None

    primary = get_primary_user()
    if primary:
        session["user_id"] = primary["id"]
        return primary
    return None


def build_calendar(user_team: str, active_league: list | None = None) -> list:
    if active_league:
        pool_teams = [r["team"] for r in active_league]
    else:
        pool_teams = list(SERIE_A_2011_12.keys())
    opponents = [t for t in pool_teams if t != user_team] or [t for t in SERIE_A_2011_12 if t != user_team]
    cal = []
    for g in range(1, TOTAL_MATCHDAYS + 1):
        opp = opponents[(g - 1) % len(opponents)]
        is_home = (g % 2 == 1)
        cal.append({
            "giornata": g,
            "opponent": opp,
            "is_home": is_home,
            "stadium": STADIUMS.get(user_team, "Stadio di Casa") if is_home else STADIUMS.get(opp, "Stadio Ospite"),
            "result": None,
        })
    return cal


def build_cup_bracket(user_team: str) -> dict:
    serie_a_teams = [t for t in SERIE_A_2011_12 if t != user_team]
    serie_b_teams = [t for t in SERIE_B_2011_12 if t != user_team]
    random.shuffle(serie_a_teams)
    random.shuffle(serie_b_teams)

    b_sample = serie_b_teams[:4]
    a_sample = serie_a_teams[:11] if user_team not in SERIE_B_2011_12 else serie_a_teams[:12]
    if user_team in SERIE_B_2011_12:
        b_sample = serie_b_teams[:3]
    pool_15 = (a_sample + b_sample)[:15]
    all_16 = [user_team] + pool_15
    random.shuffle(all_16)

    ottavi = []
    for i in range(0, 16, 2):
        ottavi.append({
            "home": all_16[i],
            "away": all_16[i + 1],
            "home_goals": None,
            "away_goals": None,
            "winner": None,
            "played": False,
        })

    quarti = [
        {"home": None, "away": None, "home_goals": None, "away_goals": None, "winner": None, "played": False}
        for _ in range(4)
    ]
    semifinali = [
        {"home": None, "away": None, "home_goals": None, "away_goals": None, "winner": None, "played": False}
        for _ in range(2)
    ]
    finale = {
        "home": None,
        "away": None,
        "home_goals": None,
        "away_goals": None,
        "winner": None,
        "runner_up": None,
        "played": False,
    }

    return {
        "ottavi": ottavi,
        "quarti": quarti,
        "semifinali": semifinali,
        "finale": finale,
        "winner": None,
        "runner_up": None,
    }


def initial_supercoppa() -> dict:
    return {
        "played": False,
        "matchday": SUPERCOPPA_MATCHDAY,
        "month": "Dicembre",
        "league_champ": None,
        "cup_champ": None,
        "cup_runner_up": None,
        "home": None,
        "away": None,
        "home_goals": None,
        "away_goals": None,
        "winner": None,
        "note": None,
    }


def formation_fit_bonus(squad: list, formation_name: str) -> float:
    req = FORMATIONS.get(formation_name, FORMATIONS["4-4-2"])
    counts = {"POR": 0, "DIF": 0, "CEN": 0, "ATT": 0}
    for p in squad:
        if (p.get("injured_days") or 0) > 0:
            continue
        r = p.get("ruolo")
        if r in counts:
            counts[r] += 1
    penalty = 0.0
    for role in ("POR", "DIF", "CEN", "ATT"):
        if counts[role] < req[role]:
            penalty += (req[role] - counts[role]) * 1.1
    return round(1.2 - penalty, 2)


def team_strength(team_name: str, player_squad: list, is_user_team: bool, difficulty: str, formation: str = "4-4-2") -> float:
    if is_user_team and player_squad:
        available = [p for p in player_squad if (p.get("injured_days") or 0) <= 0]
        pool = available if available else player_squad
        starters = [p for p in pool if p.get("starter")]
        lineup = starters[:11] if len(starters) >= 7 else sorted(pool, key=lambda x: x["overall"], reverse=True)[:11]
        avg_ovr = sum(p["overall"] for p in lineup) / len(lineup)
        avg_stamina = sum((p.get("stamina") if p.get("stamina") is not None else 100) for p in lineup) / len(lineup)
        stamina_mod = (avg_stamina - 80.0) * 0.035
        bonus = DIFFICULTY_MULTIPLIERS.get(difficulty, DIFFICULTY_MULTIPLIERS["medio"])["ai_bonus"]
        fit = formation_fit_bonus(lineup, formation)
        return avg_ovr - bonus + fit + stamina_mod
    base_squad = get_team_roster(team_name)
    if base_squad:
        top11 = sorted(base_squad, key=lambda x: x["overall"], reverse=True)[:11]
        return sum(p["overall"] for p in top11) / len(top11)
    return 75.0


def initial_standings() -> list:
    return [
        {"team": team, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0}
        for team in SERIE_A_2011_12
    ]


def initial_serie_b_standings() -> list:
    return [
        {"team": team, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0}
        for team in SERIE_B_2011_12
    ]


def sort_standings(rows: list) -> list:
    return sorted(
        rows,
        key=lambda r: (r["points"], r["gf"] - r["ga"], r["gf"], r["team"]),
        reverse=True,
    )


def season_display_label(season_num: int) -> str:
    start_year = 2011 + (season_num - 1)
    end_year_short = str((start_year + 1) % 100).zfill(2)
    return f"{start_year}/{end_year_short}"


def parse_season_num(season_label: str) -> int:
    try:
        start_year = int(str(season_label).split("/")[0])
        return max(1, start_year - 2011 + 1)
    except Exception:
        return 1


def hydrate_career(row) -> dict:
    item = dict(row)
    squad = json.loads(item.pop("squad_json"))
    for p in squad:
        if "injured_days" not in p:
            p["injured_days"] = 0
        if "stamina" not in p:
            p["stamina"] = 100
        if p.get("zona") not in PITCH_ZONES:
            p["zona"] = default_zone_for_role(p.get("ruolo", "CEN"))
    if squad and not any(p.get("starter") for p in squad):
        top_names = pick_balanced_starters(squad)
        for p in squad:
            p["starter"] = p["nome"] in top_names
    item["squad"] = squad

    standings = json.loads(item["standings_json"]) if item.get("standings_json") else initial_standings()
    item["standings"] = sort_standings(standings)
    item.pop("standings_json", None)

    b_standings = json.loads(item["serie_b_standings_json"]) if item.get("serie_b_standings_json") else initial_serie_b_standings()
    existing_b_teams = {r["team"] for r in b_standings}
    for team in SERIE_B_2011_12:
        if team not in existing_b_teams and team not in {r["team"] for r in item["standings"]}:
            b_standings.append({"team": team, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0})
    item["serie_b_standings"] = sort_standings(b_standings)
    item.pop("serie_b_standings_json", None)

    item["current_league"] = "Serie B" if any(r["team"] == item["team_name"] for r in item["serie_b_standings"]) else "Serie A"

    item["last_match"] = json.loads(item["last_match_json"]) if item.get("last_match_json") else None
    item.pop("last_match_json", None)
    active_list = item["serie_b_standings"] if item["current_league"] == "Serie B" else item["standings"]
    item["calendar"] = json.loads(item["calendar_json"]) if item.get("calendar_json") else build_calendar(item["team_name"], active_list)
    item.pop("calendar_json", None)
    item["history"] = json.loads(item["history_json"]) if item.get("history_json") else []
    item.pop("history_json", None)
    item["trophy_cabinet"] = json.loads(item["trophy_cabinet_json"]) if item.get("trophy_cabinet_json") else []
    item.pop("trophy_cabinet_json", None)
    item["scorers_tally"] = json.loads(item["scorers_json"]) if item.get("scorers_json") else {}
    item.pop("scorers_json", None)
    item["recent_form"] = json.loads(item["form_json"]) if item.get("form_json") else []
    item.pop("form_json", None)
    item["cup_status"] = item.get("cup_status") or "In corsa"
    item["cup_bracket"] = json.loads(item["cup_bracket_json"]) if item.get("cup_bracket_json") else build_cup_bracket(item["team_name"])
    item.pop("cup_bracket_json", None)
    item["supercoppa"] = json.loads(item["supercoppa_json"]) if item.get("supercoppa_json") else initial_supercoppa()
    item.pop("supercoppa_json", None)
    item["league_injuries"] = json.loads(item["league_injuries_json"]) if item.get("league_injuries_json") else []
    item.pop("league_injuries_json", None)
    item["formation"] = item.get("formation") or "4-4-2"
    item["morale"] = item.get("morale") or "Carico"
    item["stadium"] = STADIUMS.get(item["team_name"], "Stadio di Casa")
    item["objective"] = TEAM_OBJECTIVES.get(item["team_name"], {"target_pos": 10, "label": "Metà Classifica", "bonus": 5.0})
    item["last_train_matchday"] = item.get("last_train_matchday") if item.get("last_train_matchday") is not None else -5
    item["can_train"] = (item["played"] - item["last_train_matchday"]) >= 5 and item["budget_mln"] >= 1.5
    item["market_open"] = True
    return item


def simulate_goal_scorers(team_name: str, goals: int, player_squad: list, is_user_team: bool) -> list:
    if goals <= 0:
        return []
    if is_user_team and player_squad:
        available = [p for p in player_squad if (p.get("injured_days") or 0) <= 0]
        starters = [p for p in (available or player_squad) if p.get("starter")]
        pool = starters if starters else (available or player_squad)
    else:
        pool = get_team_roster(team_name)
    att_or_cen = [p for p in pool if p["ruolo"] in ("ATT", "CEN")] or pool
    scorers = []
    for _ in range(goals):
        p = random.choice(att_or_cen)
        minute = random.randint(2, 90)
        scorers.append({"nome": p["nome"], "minuto": minute})
    scorers.sort(key=lambda x: x["minuto"])
    return scorers


def simulate_cards(team_name: str, player_squad: list, is_user_team: bool) -> dict:
    if is_user_team and player_squad:
        available = [p for p in player_squad if (p.get("injured_days") or 0) <= 0]
        starters = [p for p in (available or player_squad) if p.get("starter")]
        pool = starters if starters else (available or player_squad)
    else:
        pool = get_team_roster(team_name)

    yellows = []
    reds = []
    candidates = list(pool)
    random.shuffle(candidates)

    num_yellows = random.choice([0, 1, 1, 2, 2, 3])
    for p in candidates[:num_yellows]:
        yellows.append({"nome": p["nome"], "minuto": random.randint(8, 88)})

    if random.random() < 0.14 and candidates:
        red_player = random.choice(candidates)
        if all(y["nome"] != red_player["nome"] for y in yellows):
            reds.append({"nome": red_player["nome"], "minuto": random.randint(15, 89)})

    yellows.sort(key=lambda x: x["minuto"])
    reds.sort(key=lambda x: x["minuto"])
    return {"yellow": yellows, "red": reds}


def sim_knockout_match(home: str, away: str, career: dict) -> dict:
    user_team = career["team_name"]
    squad = career["squad"]
    diff = career["difficulty"]
    formation = career["formation"]

    s_h = team_strength(home, squad, home == user_team, diff, formation) + 1.1
    s_a = team_strength(away, squad, away == user_team, diff, formation)
    d_s = (s_h - s_a) / 8.0

    hg = max(0, int(round(random.gauss(1.3 + d_s * 0.65, 1.0))))
    ag = max(0, int(round(random.gauss(1.1 - d_s * 0.65, 0.95))))
    if hg == ag:
        if s_h + random.uniform(-1.5, 1.5) >= s_a:
            hg += 1
        else:
            ag += 1

    winner = home if hg > ag else away
    runner_up = away if winner == home else home
    return {
        "home": home,
        "away": away,
        "home_goals": hg,
        "away_goals": ag,
        "winner": winner,
        "runner_up": runner_up,
        "played": True,
    }


def add_trophy(career: dict, title: str, season_label: str, detail: str):
    cabinet = list(career.get("trophy_cabinet") or [])
    if not any(t.get("title") == title and t.get("season") == season_label for t in cabinet):
        cabinet.append({
            "title": title,
            "season": season_label,
            "detail": detail,
        })
        career["trophy_cabinet"] = cabinet


def advance_cup_round(career: dict) -> str | None:
    bracket = career.get("cup_bracket") or build_cup_bracket(career["team_name"])
    user_team = career["team_name"]
    note = None

    if not all(m.get("played") for m in bracket["ottavi"]):
        for m in bracket["ottavi"]:
            res = sim_knockout_match(m["home"], m["away"], career)
            m.update(res)
            if user_team in (m["home"], m["away"]) and m["winner"] != user_team:
                career["cup_status"] = "Eliminato agli Ottavi"
                note = "Eliminato agli Ottavi di Coppa Italia."
        for idx, q in enumerate(bracket["quarti"]):
            q["home"] = bracket["ottavi"][idx * 2]["winner"]
            q["away"] = bracket["ottavi"][idx * 2 + 1]["winner"]

    elif not all(m.get("played") for m in bracket["quarti"]):
        for m in bracket["quarti"]:
            res = sim_knockout_match(m["home"], m["away"], career)
            m.update(res)
            if user_team in (m["home"], m["away"]) and m["winner"] != user_team:
                career["cup_status"] = "Eliminato ai Quarti"
                note = "Eliminato ai Quarti di Coppa Italia."
        for idx, sf in enumerate(bracket["semifinali"]):
            sf["home"] = bracket["quarti"][idx * 2]["winner"]
            sf["away"] = bracket["quarti"][idx * 2 + 1]["winner"]

    elif not all(m.get("played") for m in bracket["semifinali"]):
        for m in bracket["semifinali"]:
            res = sim_knockout_match(m["home"], m["away"], career)
            m.update(res)
            if user_team in (m["home"], m["away"]) and m["winner"] != user_team:
                career["cup_status"] = "Eliminato in Semifinale"
                note = "Cammino in Coppa Italia fermato in semifinale."
        bracket["finale"]["home"] = bracket["semifinali"][0]["winner"]
        bracket["finale"]["away"] = bracket["semifinali"][1]["winner"]

    elif not bracket["finale"].get("played"):
        res = sim_knockout_match(bracket["finale"]["home"], bracket["finale"]["away"], career)
        bracket["finale"].update(res)
        bracket["winner"] = res["winner"]
        bracket["runner_up"] = res["runner_up"]
        if res["winner"] == user_team:
            career["cup_status"] = "Campione Coppa Italia 🏆"
            career["budget_mln"] = round(career["budget_mln"] + 4.5, 1)
            add_trophy(career, "Coppa Italia", career["season_label"], f"Finale vinta {res['home_goals']}-{res['away_goals']} contro {res['runner_up']}")
            note = "Hai vinto la Finale di Coppa Italia (+€4.5M)!"
        elif res["runner_up"] == user_team:
            career["cup_status"] = "Finalista Coppa Italia"
            career["budget_mln"] = round(career["budget_mln"] + 2.0, 1)
            note = "Finalista di Coppa Italia (+€2.0M)."
        else:
            if "Eliminato" not in (career.get("cup_status") or ""):
                career["cup_status"] = f"Vinta da {res['winner']}"

    career["cup_bracket"] = bracket
    return note


def play_supercoppa_december(career: dict) -> str | None:
    sc = career.get("supercoppa") or initial_supercoppa()
    if sc.get("played"):
        return None

    sorted_st = sort_standings(career["standings"])
    league_leader = sorted_st[0]["team"] if sorted_st else career["team_name"]

    bracket = career.get("cup_bracket") or {}
    cup_winner = bracket.get("winner")
    cup_runner_up = bracket.get("runner_up")

    if not cup_winner:
        contenders = [r["team"] for r in sorted_st[:4]]
        if len(contenders) < 2:
            contenders = list(SERIE_A_2011_12.keys())[:2]
        cup_winner = contenders[1] if contenders[1] != league_leader else contenders[0]
        cup_runner_up = contenders[2] if len(contenders) > 2 and contenders[2] not in (league_leader, cup_winner) else contenders[0]

    if cup_winner == league_leader:
        second_team = cup_runner_up if (cup_runner_up and cup_runner_up != league_leader) else (
            sorted_st[1]["team"] if len(sorted_st) > 1 else "Milan"
        )
        sc_home = league_leader
        sc_away = second_team
        sc_note = f"Doppietta/Primato {league_leader}: in Supercoppa va la finalista di Coppa Italia ({second_team})."
    else:
        sc_home = league_leader
        sc_away = cup_winner
        sc_note = f"Sfida di Dicembre: {league_leader} (Campionato) vs {cup_winner} (Coppa Italia)."

    res = sim_knockout_match(sc_home, sc_away, career)
    sc.update({
        "played": True,
        "league_champ": league_leader,
        "cup_champ": cup_winner,
        "cup_runner_up": cup_runner_up,
        "home": sc_home,
        "away": sc_away,
        "home_goals": res["home_goals"],
        "away_goals": res["away_goals"],
        "winner": res["winner"],
        "note": sc_note,
    })
    career["supercoppa"] = sc

    user_team = career["team_name"]
    if res["winner"] == user_team:
        career["budget_mln"] = round(career["budget_mln"] + 2.5, 1)
        add_trophy(career, "Supercoppa Italiana", career["season_label"], f"Vinta a Dicembre ({res['home_goals']}-{res['away_goals']})")
        return f"Supercoppa (Dicembre): {sc_home} {res['home_goals']}-{res['away_goals']} {sc_away} — Hai vinto il trofeo (+€2.5M)! ({sc_note})"
    if user_team in (sc_home, sc_away):
        return f"Supercoppa (Dicembre): {sc_home} {res['home_goals']}-{res['away_goals']} {sc_away} — Sconfitta in finale. ({sc_note})"
    return f"Supercoppa (Dicembre): {sc_home} {res['home_goals']}-{res['away_goals']} {sc_away} — Vince {res['winner']}. ({sc_note})"


def step_single_matchday(career: dict):
    next_giornata = career["played"] + 1
    user_team = career["team_name"]
    squad = career["squad"]
    diff = career["difficulty"]
    formation = career["formation"]

    for p in squad:
        if (p.get("injured_days") or 0) > 0:
            p["injured_days"] = max(0, int(p["injured_days"]) - 1)
            p["stamina"] = min(100, int(p.get("stamina", 80)) + 12)
        elif p.get("starter"):
            drain = random.randint(5, 10)
            p["stamina"] = max(45, int(p.get("stamina", 100)) - drain)
        else:
            p["stamina"] = min(100, int(p.get("stamina", 80)) + 14)

    league_inj = []
    for item in (career.get("league_injuries") or []):
        days_left = int(item.get("days", 0)) - 1
        if days_left > 0:
            league_inj.append({**item, "days": days_left})

    standings_map = {r["team"]: r for r in career["standings"]}
    b_map = {r["team"]: r for r in career["serie_b_standings"]}

    user_in_b = user_team in b_map
    active_map = b_map if user_in_b else standings_map

    cal = career["calendar"]
    fixture = cal[next_giornata - 1]
    opponent = fixture["opponent"]
    if opponent not in active_map:
        others_b = [t for t in active_map if t != user_team]
        opponent = random.choice(others_b) if others_b else user_team
        fixture["opponent"] = opponent

    is_home = fixture["is_home"]
    home_team = user_team if is_home else opponent
    away_team = opponent if is_home else user_team

    s_home = team_strength(home_team, squad, home_team == user_team, diff, formation) + 1.6
    s_away = team_strength(away_team, squad, away_team == user_team, diff, formation)

    diff_score = (s_home - s_away) / 8.0
    home_goals = max(0, int(round(random.gauss(1.35 + diff_score * 0.65, 1.05))))
    away_goals = max(0, int(round(random.gauss(1.15 - diff_score * 0.65, 1.0))))

    def apply_result(target_map, t_name, gf, ga):
        if t_name not in target_map:
            return
        st = target_map[t_name]
        st["played"] += 1
        st["gf"] += gf
        st["ga"] += ga
        if gf > ga:
            st["won"] += 1
            st["points"] += 3
        elif gf == ga:
            st["drawn"] += 1
            st["points"] += 1
        else:
            st["lost"] += 1

    apply_result(active_map, home_team, home_goals, away_goals)
    apply_result(active_map, away_team, away_goals, home_goals)

    active_teams = list(active_map.keys())
    other_teams = [t for t in active_teams if t not in (home_team, away_team)]
    random.shuffle(other_teams)
    for i in range(0, len(other_teams) - 1, 2):
        t1, t2 = other_teams[i], other_teams[i + 1]
        st1 = team_strength(t1, squad, False, diff, formation) + 1.2
        st2 = team_strength(t2, squad, False, diff, formation)
        d_s = (st1 - st2) / 8.0
        g1 = max(0, int(round(random.gauss(1.3 + d_s * 0.6, 1.0))))
        g2 = max(0, int(round(random.gauss(1.15 - d_s * 0.6, 0.95))))
        apply_result(active_map, t1, g1, g2)
        apply_result(active_map, t2, g2, g1)

    other_map = standings_map if user_in_b else b_map
    other_list = list(other_map.keys())
    random.shuffle(other_list)
    for i in range(0, len(other_list) - 1, 2):
        t1, t2 = other_list[i], other_list[i + 1]
        s1 = team_strength(t1, squad, False, diff, formation) + 1.1
        s2 = team_strength(t2, squad, False, diff, formation)
        d_s = (s1 - s2) / 8.0
        g1 = max(0, int(round(random.gauss(1.25 + d_s * 0.6, 0.95))))
        g2 = max(0, int(round(random.gauss(1.1 - d_s * 0.6, 0.95))))
        apply_result(other_map, t1, g1, g2)
        apply_result(other_map, t2, g2, g1)

    user_goals = home_goals if is_home else away_goals
    opp_goals = away_goals if is_home else home_goals
    if user_goals > opp_goals:
        outcome = "V"
        morale = "Entusiasta"
        budget_gain = 0.9
    elif user_goals == opp_goals:
        outcome = "P"
        morale = "Concentrato"
        budget_gain = 0.4
    else:
        outcome = "S"
        morale = "Sotto pressione"
        budget_gain = 0.2

    fixture["result"] = f"{outcome} {user_goals}-{opp_goals}"

    recent_form = list(career.get("recent_form") or [])
    recent_form.append(outcome)
    career["recent_form"] = recent_form[-5:]

    injury_note = None
    if random.random() < 0.08:
        eligible_inj = [p for p in squad if (p.get("injured_days") or 0) <= 0]
        if eligible_inj:
            injured_player = random.choice(eligible_inj)
            days = random.choice([1, 2, 3])
            injured_player["injured_days"] = days
            injured_player["starter"] = False
            injury_note = f"{injured_player['nome']} infortunato: out per {days} giornata/e."

    if random.random() < 0.16:
        rival_teams = [t for t in list(standings_map.keys()) + list(b_map.keys()) if t != user_team and get_team_roster(t)]
        if rival_teams:
            r_team = random.choice(rival_teams)
            r_roster = get_team_roster(r_team)
            r_pl = random.choice(r_roster)
            if all(not (x["team"] == r_team and x["nome"] == r_pl["nome"]) for x in league_inj):
                league_inj.append({
                    "team": r_team,
                    "nome": r_pl["nome"],
                    "ruolo": r_pl["ruolo"],
                    "days": random.choice([1, 2, 3]),
                })
    career["league_injuries"] = league_inj[:20]

    cards_home = simulate_cards(home_team, squad, home_team == user_team)
    cards_away = simulate_cards(away_team, squad, away_team == user_team)
    user_cards = cards_home if is_home else cards_away
    cards_parts = []
    if user_cards["yellow"]:
        cards_parts.append("🟨 " + ", ".join(f"{c['nome']} ({c['minuto']}')" for c in user_cards["yellow"]))
    if user_cards["red"]:
        cards_parts.append("🟥 " + ", ".join(f"{c['nome']} ({c['minuto']}')" for c in user_cards["red"]))
    cards_note = " · ".join(cards_parts) if cards_parts else None

    career["standings"] = sort_standings(list(standings_map.values()))
    career["serie_b_standings"] = sort_standings(list(b_map.values()))

    cup_note = None
    if next_giornata in (6, 12, 18, 26):
        cup_note = advance_cup_round(career)

    supercoppa_note = None
    if next_giornata == SUPERCOPPA_MATCHDAY:
        supercoppa_note = play_supercoppa_december(career)

    user_st = active_map[user_team]
    finestra = career["finestra_mercato"]
    if user_st["played"] == 19:
        finestra = "Mercato Invernale"
    elif user_st["played"] == 22:
        finestra = "Chiuso (Corso Stagione)"
    elif user_st["played"] == 1:
        finestra = "Chiuso (Inizio Campionato)"

    scorers_home = simulate_goal_scorers(home_team, home_goals, squad, home_team == user_team)
    scorers_away = simulate_goal_scorers(away_team, away_goals, squad, away_team == user_team)

    user_scorers = scorers_home if is_home else scorers_away
    tally = career["scorers_tally"]
    for sc in user_scorers:
        tally[sc["nome"]] = tally.get(sc["nome"], 0) + 1

    last_match = {
        "giornata": next_giornata,
        "season": career["season_label"],
        "home_team": home_team,
        "away_team": away_team,
        "home_goals": home_goals,
        "away_goals": away_goals,
        "stadium": fixture["stadium"],
        "scorers_home": scorers_home,
        "scorers_away": scorers_away,
        "cards_note": cards_note,
        "injury_note": injury_note,
        "cup_note": cup_note,
        "supercoppa_note": supercoppa_note,
    }

    career["played"] = user_st["played"]
    career["won"] = user_st["won"]
    career["drawn"] = user_st["drawn"]
    career["lost"] = user_st["lost"]
    career["goals_for"] = user_st["gf"]
    career["goals_against"] = user_st["ga"]
    career["points"] = user_st["points"]
    career["budget_mln"] = round(career["budget_mln"] + budget_gain, 1)
    career["finestra_mercato"] = finestra
    career["morale"] = morale
    career["squad"] = squad
    career["last_match"] = last_match
    career["calendar"] = cal
    career["scorers_tally"] = tally
    return last_match


def save_career_progress(db: DBWrapper, user_id: int, career_id: int, career: dict):
    db.execute(
        """
        UPDATE careers
        SET played = ?, won = ?, drawn = ?, lost = ?,
            goals_for = ?, goals_against = ?, points = ?,
            budget_mln = ?, finestra_mercato = ?, morale = ?, cup_status = ?,
            squad_json = ?, standings_json = ?, serie_b_standings_json = ?,
            last_match_json = ?, calendar_json = ?, history_json = ?,
            trophy_cabinet_json = ?, scorers_json = ?, form_json = ?,
            cup_bracket_json = ?, supercoppa_json = ?, league_injuries_json = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND user_id = ?
        """,
        (
            career["played"],
            career["won"],
            career["drawn"],
            career["lost"],
            career["goals_for"],
            career["goals_against"],
            career["points"],
            career["budget_mln"],
            career["finestra_mercato"],
            career["morale"],
            career.get("cup_status") or "In corsa",
            json.dumps(career["squad"], ensure_ascii=False),
            json.dumps(career["standings"], ensure_ascii=False),
            json.dumps(career["serie_b_standings"], ensure_ascii=False),
            json.dumps(career["last_match"], ensure_ascii=False) if career["last_match"] else None,
            json.dumps(career["calendar"], ensure_ascii=False),
            json.dumps(career.get("history") or [], ensure_ascii=False),
            json.dumps(career.get("trophy_cabinet") or [], ensure_ascii=False),
            json.dumps(career["scorers_tally"], ensure_ascii=False),
            json.dumps(career.get("recent_form") or [], ensure_ascii=False),
            json.dumps(career.get("cup_bracket"), ensure_ascii=False),
            json.dumps(career.get("supercoppa"), ensure_ascii=False),
            json.dumps(career.get("league_injuries") or [], ensure_ascii=False),
            career_id,
            user_id,
        ),
    )


@app.route("/")
def index():
    return render_template("index.html", max_careers=MAX_CAREERS_PER_USER)


@app.route("/sw.js")
def service_worker():
    return send_from_directory("static", "sw.js", mimetype="application/javascript")


@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""

    if len(username) < 3 or len(username) > 24:
        return jsonify({"error": "Il nome utente deve avere tra 3 e 24 caratteri."}), 400
    if len(password) < 4:
        return jsonify({"error": "La password deve avere almeno 4 caratteri."}), 400

    db = get_db()
    exists = db.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if exists:
        db.close()
        return jsonify({"error": "Nome utente già in uso. Scegline un altro."}), 409

    if db.is_pg:
        row = db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?) RETURNING id",
            (username, hash_password(password)),
        ).fetchone()
        user_id = row["id"]
    else:
        cur = db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username, hash_password(password)),
        )
        user_id = cur.lastrowid
    db.commit()
    db.close()

    session.pop("signed_out", None)
    session["user_id"] = user_id
    return jsonify({"user": {"id": user_id, "username": username}}), 201


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""

    db = get_db()
    user = db.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    db.close()

    if not user or not verify_password(password, user["password_hash"]):
        return jsonify({"error": "Credenziali non valide."}), 401

    session.pop("signed_out", None)
    session["user_id"] = user["id"]
    return jsonify({"user": {"id": user["id"], "username": user["username"]}})


@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.pop("user_id", None)
    session["signed_out"] = True
    return jsonify({"ok": True})


@app.route("/api/state", methods=["GET"])
def state():
    user = current_user()
    teams_a_meta = [
        {
            "name": team,
            "citta": info["citta"],
            "budget_base": info["budget_base"],
            "num_giocatori": len(info["rosa"]),
            "avg_ovr": round(sum(p["overall"] for p in info["rosa"]) / len(info["rosa"]), 1),
            "stadium": STADIUMS.get(team, "Stadio di Casa"),
            "objective": TEAM_OBJECTIVES.get(team, {}).get("label", "Metà Classifica"),
        }
        for team, info in SERIE_A_2011_12.items()
    ]
    teams_b_meta = [
        {
            "name": team,
            "citta": info["citta"],
            "budget_base": info["budget_base"],
            "num_giocatori": len(info["rosa"]),
            "avg_ovr": round(sum(p["overall"] for p in info["rosa"]) / len(info["rosa"]), 1),
            "stadium": STADIUMS.get(team, "Stadio di Casa"),
            "objective": TEAM_OBJECTIVES.get(team, {}).get("label", "Zona Playoff"),
        }
        for team, info in SERIE_B_2011_12.items()
    ]

    if not user:
        return jsonify({
            "logged_in": False,
            "teams": teams_a_meta,
            "teams_b": teams_b_meta,
            "difficulties": DIFFICULTY_MULTIPLIERS,
            "formations": FORMATIONS,
            "pitch_zones": PITCH_ZONES,
            "max_careers": MAX_CAREERS_PER_USER,
            "careers": [],
            "market_pool": FULL_MARKET_CATALOG,
        })

    db = get_db()
    rows = db.execute(
        """
        SELECT id, career_name, team_name, difficulty, season_label, finestra_mercato,
               budget_mln, points, played, won, drawn, lost, goals_for, goals_against,
               squad_json, standings_json, serie_b_standings_json, last_match_json,
               formation, morale, calendar_json, history_json, trophy_cabinet_json,
               scorers_json, form_json, cup_status, cup_bracket_json, supercoppa_json,
               league_injuries_json, last_train_matchday, updated_at
        FROM careers
        WHERE user_id = ?
        ORDER BY updated_at DESC, id DESC
        """,
        (user["id"],),
    ).fetchall()
    db.close()

    careers = [hydrate_career(r) for r in rows]

    return jsonify({
        "logged_in": True,
        "user": user,
        "teams": teams_a_meta,
        "teams_b": teams_b_meta,
        "difficulties": DIFFICULTY_MULTIPLIERS,
        "formations": FORMATIONS,
        "pitch_zones": PITCH_ZONES,
        "max_careers": MAX_CAREERS_PER_USER,
        "careers": careers,
        "market_pool": FULL_MARKET_CATALOG,
    })


@app.route("/api/careers", methods=["POST"])
def create_career():
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    data = request.get_json(silent=True) or {}
    career_name = (data.get("career_name") or "").strip()
    team_name = (data.get("team_name") or "").strip()
    difficulty = (data.get("difficulty") or "medio").strip().lower()
    formation = (data.get("formation") or "4-4-2").strip()

    if not career_name or len(career_name) > 40:
        return jsonify({"error": "Inserisci un nome carriera (massimo 40 caratteri)."}), 400
    if team_name not in SERIE_A_2011_12 and team_name not in SERIE_B_2011_12:
        return jsonify({"error": "Squadra di Serie A o Serie B 2011/12 non valida."}), 400
    if difficulty not in DIFFICULTY_MULTIPLIERS:
        return jsonify({"error": "Difficoltà non valida."}), 400
    if formation not in FORMATIONS:
        formation = "4-4-2"

    db = get_db()
    count = db.execute("SELECT COUNT(*) AS cnt FROM careers WHERE user_id = ?", (user["id"],)).fetchone()["cnt"]
    if count >= MAX_CAREERS_PER_USER:
        db.close()
        return jsonify({"error": f"Hai raggiunto il limite massimo di {MAX_CAREERS_PER_USER} carriere per account."}), 400

    is_serie_b = team_name in SERIE_B_2011_12
    team_data = SERIE_B_2011_12[team_name] if is_serie_b else SERIE_A_2011_12[team_name]
    budget = round(team_data["budget_base"] * DIFFICULTY_MULTIPLIERS[difficulty]["budget_factor"], 1)
    rosa = [
        dict(p, injured_days=0, stamina=100, zona=default_zone_for_role(p["ruolo"]))
        for p in team_data["rosa"]
    ]
    top_names = pick_balanced_starters(rosa)
    for p in rosa:
        p["starter"] = p["nome"] in top_names

    st_a = initial_standings()
    st_b = initial_serie_b_standings()
    active_cal = build_calendar(team_name, st_b if is_serie_b else st_a)

    sql_insert = """
        INSERT INTO careers (
            user_id, career_name, team_name, difficulty, season_label,
            finestra_mercato, budget_mln, squad_json, standings_json,
            serie_b_standings_json, formation, morale, calendar_json,
            history_json, trophy_cabinet_json, scorers_json, form_json,
            cup_status, cup_bracket_json, supercoppa_json,
            league_injuries_json, last_train_matchday
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    params = (
        user["id"],
        career_name,
        team_name,
        difficulty,
        "2011/12",
        "Mercato Estivo",
        budget,
        json.dumps(rosa, ensure_ascii=False),
        json.dumps(st_a, ensure_ascii=False),
        json.dumps(st_b, ensure_ascii=False),
        formation,
        "Carico",
        json.dumps(active_cal, ensure_ascii=False),
        json.dumps([], ensure_ascii=False),
        json.dumps([], ensure_ascii=False),
        json.dumps({}, ensure_ascii=False),
        json.dumps([], ensure_ascii=False),
        "In corsa",
        json.dumps(build_cup_bracket(team_name), ensure_ascii=False),
        json.dumps(initial_supercoppa(), ensure_ascii=False),
        json.dumps([], ensure_ascii=False),
        -5,
    )
    if db.is_pg:
        row = db.execute(sql_insert + " RETURNING id", params).fetchone()
        career_id = row["id"]
    else:
        cur = db.execute(sql_insert, params)
        career_id = cur.lastrowid
    db.commit()
    db.close()

    league_label = "Serie B" if is_serie_b else "Serie A"
    return jsonify({"id": career_id, "message": f"Carriera {league_label} con {team_name} creata ({len(rosa)} giocatori in rosa)!"}), 201


@app.route("/api/careers/<int:career_id>/formation", methods=["POST"])
def update_formation(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    data = request.get_json(silent=True) or {}
    formation = (data.get("formation") or "").strip()
    if formation not in FORMATIONS:
        return jsonify({"error": "Modulo non valido. Scegli tra 4-4-2, 4-3-3, 3-5-2 o 4-2-3-1."}), 400

    db = get_db()
    row = db.execute("SELECT id FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    db.execute(
        "UPDATE careers SET formation = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
        (formation, career_id, user["id"]),
    )
    db.commit()
    db.close()

    return jsonify({"message": f"Formazione impostata su {formation}!"})


@app.route("/api/careers/<int:career_id>/move-player", methods=["POST"])
def move_player_zone(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    data = request.get_json(silent=True) or {}
    player_name = (data.get("player_name") or "").strip()
    zona = (data.get("zona") or "").strip().upper()
    make_starter = bool(data.get("make_starter", True))

    if zona not in PITCH_ZONES:
        return jsonify({"error": "Zona del campo non valida."}), 400

    db = get_db()
    row = db.execute("SELECT * FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    career = hydrate_career(row)
    squad = career["squad"]
    target = next((p for p in squad if p["nome"] == player_name), None)
    if not target:
        db.close()
        return jsonify({"error": "Calciatore non trovato nella rosa."}), 404

    if (target.get("injured_days") or 0) > 0:
        db.close()
        return jsonify({"error": f"{target['nome']} è infortunato e non può essere schierato."}), 400

    target["zona"] = zona
    if make_starter and not target.get("starter"):
        current_starters = sum(1 for p in squad if p.get("starter") and (p.get("injured_days") or 0) <= 0)
        if current_starters >= 11:
            db.close()
            return jsonify({"error": "Hai già 11 titolari! Togli un titolare per schierarlo."}), 400
        target["starter"] = True

    db.execute(
        "UPDATE careers SET squad_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
        (json.dumps(squad, ensure_ascii=False), career_id, user["id"]),
    )
    db.commit()
    db.close()

    return jsonify({"message": f"{target['nome']} spostato su {zona}."})


@app.route("/api/careers/<int:career_id>/starter", methods=["POST"])
def toggle_starter(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    data = request.get_json(silent=True) or {}
    player_name = (data.get("player_name") or "").strip()

    db = get_db()
    row = db.execute("SELECT * FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    career = hydrate_career(row)
    squad = career["squad"]
    target = next((p for p in squad if p["nome"] == player_name), None)
    if not target:
        db.close()
        return jsonify({"error": "Calciatore non trovato nella rosa."}), 404

    if (target.get("injured_days") or 0) > 0:
        db.close()
        return jsonify({"error": f"{target['nome']} è infortunato e non può scendere in campo."}), 400

    current_starters = sum(1 for p in squad if p.get("starter") and (p.get("injured_days") or 0) <= 0)
    if target.get("starter"):
        target["starter"] = False
    else:
        if current_starters >= 11:
            db.close()
            return jsonify({"error": "Hai già 11 titolari! Togli un titolare prima di inserirne un altro."}), 400
        target["starter"] = True

    db.execute(
        "UPDATE careers SET squad_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
        (json.dumps(squad, ensure_ascii=False), career_id, user["id"]),
    )
    db.commit()
    db.close()

    return jsonify({"message": f"Aggiornato stato titolare di {target['nome']}."})


@app.route("/api/careers/<int:career_id>/train", methods=["POST"])
def train_squad(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    db = get_db()
    row = db.execute("SELECT * FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    career = hydrate_career(row)
    if (career["played"] - career["last_train_matchday"]) < 5:
        db.close()
        wait = 5 - (career["played"] - career["last_train_matchday"])
        return jsonify({"error": f"Ritiro intensivo disponibile tra {wait} giornate."}), 400
    if career["budget_mln"] < 1.5:
        db.close()
        return jsonify({"error": "Servono €1.5M per organizzare il ritiro intensivo."}), 400

    squad = career["squad"]
    for p in squad:
        p["stamina"] = 100
        if (p.get("injured_days") or 0) > 0:
            p["injured_days"] = max(0, int(p["injured_days"]) - 1)

    eligibles = [p for p in squad if p["overall"] < 95]
    if not eligibles:
        db.close()
        return jsonify({"error": "Tutti i giocatori sono già al massimo livello!"}), 400

    chosen = random.choice(eligibles)
    chosen["overall"] += 1
    chosen["valore"] = round(float(chosen["valore"]) + 1.0, 1)
    new_budget = round(career["budget_mln"] - 1.5, 1)

    db.execute(
        """
        UPDATE careers
        SET budget_mln = ?, squad_json = ?, last_train_matchday = ?,
            morale = 'Carico', updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND user_id = ?
        """,
        (new_budget, json.dumps(squad, ensure_ascii=False), career["played"], career_id, user["id"]),
    )
    db.commit()
    db.close()

    return jsonify({"message": f"Ritiro completato! Energia al 100% per tutti e {chosen['nome']} sale a {chosen['overall']} OVR!"})


@app.route("/api/careers/<int:career_id>/play", methods=["POST"])
def play_matchday(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    db = get_db()
    row = db.execute("SELECT * FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    career = hydrate_career(row)
    if career["played"] >= TOTAL_MATCHDAYS:
        db.close()
        return jsonify({"error": "Stagione completata (38/38 giornate)! Avvia la nuova stagione."}), 400

    last_match = step_single_matchday(career)
    save_career_progress(db, user["id"], career_id, career)
    db.commit()
    db.close()

    return jsonify({"last_match": last_match})


@app.route("/api/careers/<int:career_id>/sim-rest", methods=["POST"])
def simulate_rest_of_season(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    db = get_db()
    row = db.execute("SELECT * FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    career = hydrate_career(row)
    if career["played"] >= TOTAL_MATCHDAYS:
        db.close()
        return jsonify({"error": "La stagione è già completa."}), 400

    while career["played"] < TOTAL_MATCHDAYS:
        step_single_matchday(career)

    save_career_progress(db, user["id"], career_id, career)
    db.commit()
    db.close()

    return jsonify({"message": f"Stagione {career['season_label']} completata! Totale punti: {career['points']}."})


@app.route("/api/careers/<int:career_id>/next-season", methods=["POST"])
def next_season(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    db = get_db()
    row = db.execute("SELECT * FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    career = hydrate_career(row)
    sorted_a = sort_standings(career["standings"])
    sorted_b = sort_standings(career["serie_b_standings"])

    user_team = career["team_name"]
    in_b = any(r["team"] == user_team for r in sorted_b)
    active_sorted = sorted_b if in_b else sorted_a
    pos = next((idx + 1 for idx, r in enumerate(active_sorted) if r["team"] == user_team), 10)

    if not in_b and pos == 1:
        add_trophy(career, "Scudetto Serie A", career["season_label"], f"Campione d'Italia con {career['points']} punti")

    relegated_a = [r["team"] for r in sorted_a[-3:]] if len(sorted_a) >= 3 else []
    promoted_b = [r["team"] for r in sorted_b[:3]] if len(sorted_b) >= 3 else []

    if in_b and pos <= 3:
        add_trophy(career, "Promozione in Serie A", career["season_label"], f"{pos}° posto in Serie B ({career['points']} pt)")

    new_a_teams = [r["team"] for r in sorted_a if r["team"] not in relegated_a] + promoted_b
    new_b_teams = [r["team"] for r in sorted_b if r["team"] not in promoted_b] + relegated_a

    seen_a = []
    for t in new_a_teams:
        if t not in seen_a:
            seen_a.append(t)
    for t in SERIE_A_2011_12:
        if len(seen_a) >= 20:
            break
        if t not in seen_a and t not in relegated_a:
            seen_a.append(t)

    seen_b = []
    for t in new_b_teams:
        if t not in seen_b:
            seen_b.append(t)
    for t in SERIE_B_2011_12:
        if len(seen_b) >= 22:
            break
        if t not in seen_b and t not in promoted_b and t not in seen_a:
            seen_b.append(t)

    new_standings_a = [
        {"team": t, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0}
        for t in seen_a
    ]
    new_standings_b = [
        {"team": t, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0}
        for t in seen_b
    ]

    obj = career["objective"]
    achieved = (pos <= obj["target_pos"])
    obj_bonus = obj["bonus"] if achieved else 0.0

    sc_winner = (career.get("supercoppa") or {}).get("winner")
    sc_trophy = " · Supercoppa 🏆" if sc_winner == user_team else ""

    history = career["history"]
    history.append({
        "season": career["season_label"],
        "position": pos,
        "points": career["points"],
        "won": career["won"],
        "drawn": career["drawn"],
        "lost": career["lost"],
        "objective_met": achieved,
        "cup": f"{'Serie B · ' if in_b else ''}{career.get('cup_status') or '—'}{sc_trophy}",
    })

    next_num = parse_season_num(career["season_label"]) + 1
    new_season_label = season_display_label(next_num)
    bonus_budget = round(career["budget_mln"] + 12.0 + obj_bonus, 1)

    for p in career["squad"]:
        p["injured_days"] = 0
        p["stamina"] = 100

    user_now_in_b = user_team in seen_b
    new_cal = build_calendar(user_team, new_standings_b if user_now_in_b else new_standings_a)

    db.execute(
        """
        UPDATE careers
        SET season_label = ?, finestra_mercato = 'Mercato Estivo',
            budget_mln = ?, points = 0, played = 0, won = 0, drawn = 0, lost = 0,
            goals_for = 0, goals_against = 0, squad_json = ?, standings_json = ?,
            serie_b_standings_json = ?, calendar_json = ?, history_json = ?,
            trophy_cabinet_json = ?, scorers_json = ?, form_json = ?,
            cup_status = 'In corsa', cup_bracket_json = ?, supercoppa_json = ?,
            league_injuries_json = ?, last_train_matchday = -5, morale = 'Carico',
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND user_id = ?
        """,
        (
            new_season_label,
            bonus_budget,
            json.dumps(career["squad"], ensure_ascii=False),
            json.dumps(new_standings_a, ensure_ascii=False),
            json.dumps(new_standings_b, ensure_ascii=False),
            json.dumps(new_cal, ensure_ascii=False),
            json.dumps(history, ensure_ascii=False),
            json.dumps(career.get("trophy_cabinet") or [], ensure_ascii=False),
            json.dumps({}, ensure_ascii=False),
            json.dumps([], ensure_ascii=False),
            json.dumps(build_cup_bracket(user_team), ensure_ascii=False),
            json.dumps(initial_supercoppa(), ensure_ascii=False),
            json.dumps([], ensure_ascii=False),
            career_id,
            user["id"],
        ),
    )
    db.commit()
    db.close()

    extra_msg = f" Obiettivo raggiunto (+€{obj_bonus:.1f}M)!" if achieved else ""
    move_msg = " Retrocessa in Serie B." if (not in_b and user_team in relegated_a) else (
        " Promossa in Serie A!" if (in_b and user_team in promoted_b) else ""
    )
    return jsonify({"message": f"Stagione {new_season_label} avviata!{move_msg}{extra_msg} Mercato Estivo aperto."})


@app.route("/api/careers/<int:career_id>/transfer", methods=["POST"])
def transfer_action(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    data = request.get_json(silent=True) or {}
    action = data.get("action")
    player_name = (data.get("player_name") or "").strip()

    db = get_db()
    row = db.execute("SELECT * FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"])).fetchone()
    if not row:
        db.close()
        return jsonify({"error": "Carriera non trovata."}), 404

    career = hydrate_career(row)
    squad = career["squad"]
    budget = float(career["budget_mln"])

    if action == "buy":
        candidate = next((p for p in FULL_MARKET_CATALOG if p["nome"] == player_name), None)
        if not candidate:
            db.close()
            return jsonify({"error": "Giocatore non trovato sul mercato."}), 404
        if any(p["nome"] == candidate["nome"] for p in squad):
            db.close()
            return jsonify({"error": "Questo calciatore è già nella tua rosa."}), 400
        if budget < candidate["valore"]:
            db.close()
            return jsonify({"error": f"Budget insufficiente (servono €{candidate['valore']:.1f}M)."}), 400

        budget = round(budget - candidate["valore"], 1)
        starters_cnt = sum(1 for p in squad if p.get("starter") and (p.get("injured_days") or 0) <= 0)
        squad.append({
            "nome": candidate["nome"],
            "ruolo": candidate["ruolo"],
            "zona": default_zone_for_role(candidate["ruolo"]),
            "valore": candidate["valore"],
            "overall": candidate["overall"],
            "injured_days": 0,
            "stamina": 100,
            "starter": starters_cnt < 11,
        })
        msg = f"Colpo di mercato! Acquistato {candidate['nome']} ({candidate['club']}) per €{candidate['valore']:.1f}M!"

    elif action == "sell":
        idx = next((i for i, p in enumerate(squad) if p["nome"] == player_name), None)
        if idx is None:
            db.close()
            return jsonify({"error": "Giocatore non presente nella tua rosa."}), 404
        if len(squad) <= 11:
            db.close()
            return jsonify({"error": "Devi mantenere almeno 11 giocatori in rosa per scendere in campo."}), 400

        sold = squad.pop(idx)
        budget = round(budget + float(sold["valore"]), 1)
        msg = f"Ceduto {sold['nome']} per €{float(sold['valore']):.1f}M! Nuovo budget: €{budget:.1f}M."

    else:
        db.close()
        return jsonify({"error": "Operazione di mercato non valida."}), 400

    db.execute(
        """
        UPDATE careers
        SET budget_mln = ?, squad_json = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND user_id = ?
        """,
        (budget, json.dumps(squad, ensure_ascii=False), career_id, user["id"]),
    )
    db.commit()
    db.close()

    return jsonify({"message": msg})


@app.route("/api/careers/<int:career_id>", methods=["DELETE"])
def delete_career(career_id: int):
    user = current_user()
    if not user:
        return jsonify({"error": "Devi prima effettuare l'accesso."}), 401

    db = get_db()
    cur = db.execute("DELETE FROM careers WHERE id = ? AND user_id = ?", (career_id, user["id"]))
    deleted = cur.rowcount
    db.commit()
    db.close()

    if not deleted:
        return jsonify({"error": "Carriera non trovata."}), 404
    return jsonify({"ok": True})


init_db()

if __name__ == "__main__":
    app.run(debug=True)