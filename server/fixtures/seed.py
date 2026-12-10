#!/usr/bin/env python3
"""Rendering fixtures: worst-case questions (matrices, display maths, SVG plots, a broken formula)
written by hand and inserted for fixture-ode-01, so the UI can be inspected without a model.
Every question still goes through app.validate, so the fixtures obey the real rules.
Usage: seed.py TOPICS_DIR DB"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as A

topics = A.Topics(Path(sys.argv[1])).all()
t = topics["fixture-ode-01"]

import math
# real logistic solution, K=1, y0=0.05, r=1: sampled, so the inflexion really sits at K/2
_pts = []
for _i in range(0, 41):
    _t = _i * 0.2
    _y = 1 / (1 + (1 / 0.05 - 1) * math.exp(-_t))
    _pts.append(f"{30 + _t / 8 * 305:.1f},{190 - _y * 170:.1f}")
CURVE = "M" + " L".join(_pts)
PLOT = ('<svg viewBox="0 0 360 220"><line x1="30" y1="190" x2="340" y2="190" stroke="black" stroke-width="1.5"/>'
        '<line x1="30" y1="190" x2="30" y2="15" stroke="black" stroke-width="1.5"/>'
        '<path d="' + CURVE + '" fill="none" stroke="#2f5d8a" stroke-width="3"/>'
        '<line x1="30" y1="20" x2="340" y2="20" stroke="black" stroke-dasharray="5,4"/>'
        '<text x="345" y="24" font-size="13">K</text><text x="332" y="208" font-size="13">t</text>'
        '<text x="6" y="14" font-size="13">y</text><text x="40" y="170" font-size="12">y₀</text></svg>')
ARROWS = ('<svg viewBox="0 0 360 90"><defs><marker id="a" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">'
          '<path d="M0,0 L6,3 L0,6 z" fill="black"/></marker></defs>'
          '<line x1="20" y1="45" x2="340" y2="45" stroke="black"/>'
          '<circle cx="90" cy="45" r="6" fill="white" stroke="black" stroke-width="2"/>'
          '<circle cx="270" cy="45" r="6" fill="black" stroke="black" stroke-width="2"/>'
          '<line x1="150" y1="45" x2="200" y2="45" stroke="#2f5d8a" stroke-width="3" marker-end="url(#a)"/>'
          '<line x1="60" y1="45" x2="35" y2="45" stroke="#2f5d8a" stroke-width="3" marker-end="url(#a)"/>'
          '<line x1="335" y1="45" x2="295" y2="45" stroke="#2f5d8a" stroke-width="3" marker-end="url(#a)"/>'
          '<text x="86" y="72" font-size="13">0</text><text x="265" y="72" font-size="13">K</text></svg>')

qs = [
    {"type": "single",
     "prompt": "Sur la figure, la courbe de $y(t)$ part de $y_0$ et tend vers l'asymptote en pointillés. "
               "Quelle valeur cette asymptote représente-t-elle pour $\\frac{dy}{dt} = r\\,y\\left(1-\\frac{y}{K}\\right)$ ?",
     "options": ["$K$, équilibre stable", "$0$, équilibre stable", "$r$, équilibre instable",
                 "$\\frac{K}{2}$, point d'inflexion seulement"],
     "correct": [0], "explanation": "La solution tend vers $y^*=K$ car $f'(K)=-r<0$ : l'équilibre est stable.",
     "evidence": {"quote": "Les points d'équilibre sont les solutions de $f(y)=0$ : ici $y^*=0$ et $y^*=K$", "page": 2},
     "figure": PLOT},
    {"type": "multiple",
     "prompt": "Soit $J=\\begin{pmatrix}\\partial_x F_1 & \\partial_y F_1\\\\ \\partial_x F_2 & \\partial_y F_2\\end{pmatrix}$. "
               "Quelles affirmations sont vraies pour $\\dot{\\mathbf{x}}=\\mathbf{F}(\\mathbf{x})$ ?",
     "options": ["Si toutes les valeurs propres de $J$ ont une partie réelle négative, l'équilibre est stable",
                 "$\\operatorname{tr}J>0$ suffit pour la stabilité",
                 "La stabilité se lit sur les valeurs propres de la jacobienne",
                 "Si $\\det J<0$, l'équilibre est un col, donc instable"],
     "correct": [0, 2, 3],
     "explanation": "Le critère de stabilité linéaire porte sur le signe des parties réelles des valeurs propres $\\lambda_i$ de $J$.",
     "evidence": {"quote": "toutes de partie réelle négative", "page": 5}},
    {"type": "input",
     "prompt": "Soit $$y(t)=\\frac{K}{1+\\left(\\frac{K}{y_0}-1\\right)e^{-rt}}$$ Quelle est la limite de $y(t)$ quand $t\\to+\\infty$ ? (en fonction de $K$)",
     "accept": ["k"], "explanation": "L'exponentielle $e^{-rt}\\to 0$, donc $y(t)\\to K$.",
     "evidence": {"quote": "Solution explicite pour $y(0)=y_0>0$", "page": 4}},
    {"type": "single",
     "prompt": "Quel schéma représente les flèches du portrait de phase de $f(y)=r\\,y(1-y/K)$ sur l'axe $y$ ?",
     "options": ["Flèches vers la droite entre $0$ et $K$, vers la gauche au-delà de $K$",
                 "Flèches toujours vers la droite", "Flèches vers $0$ de chaque côté"],
     "correct": [0], "explanation": "$f>0$ sur $]0,K[$ donc $y$ croît ; $f<0$ pour $y>K$.",
     "evidence": {"quote": "la flèche pointe vers $K$ entre les deux racines", "page": 3}, "figure": ARROWS},
    {"type": "single",
     "prompt": "Formule volontairement cassée : $\\frac{a$ puis une valide $x^2$. Que vaut $f'(0)$ ?",
     "options": ["$r$", "$-r$", "$0$"], "correct": [0], "explanation": "$f'(0)=r>0$, instable.",
     "evidence": {"quote": "donc $f'(0)=r>0$ (instable)", "page": 3}},
]
ok = [A.validate(q, t) for q in qs]
A.Store(sys.argv[2]).add(t, ok)
print("seeded", len(ok), "fixture questions")
