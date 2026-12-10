---
id: fixture-ode-01
title: "FIXTURE — Équation logistique et stabilité"
course: fixture
source: "FIXTURE/Maths/ode.pdf"
pages: [1, 6]
tokens_est: 700
concepts: ["équation logistique", "points d'équilibre", "stabilité linéaire", "matrice jacobienne"]
worker: fixture
reviewed_by: fixture
---

# Équation logistique et stabilité

## À retenir
- L'équation logistique s'écrit $\frac{dy}{dt} = r\,y\left(1-\frac{y}{K}\right)$ avec $r>0$ le taux de croissance et $K>0$ la capacité d'accueil (p.2).
- Les points d'équilibre sont les solutions de $f(y)=0$ : ici $y^*=0$ et $y^*=K$ (p.2).
- Un équilibre $y^*$ est stable si $f'(y^*)<0$ et instable si $f'(y^*)>0$ (p.3).

## Définitions
- **Point d'équilibre** : valeur $y^*$ telle que $f(y^*)=0$ ; la solution constante $y(t)=y^*$ est solution (p.2).
- **Stabilité linéaire** : on linéarise $\dot{u}=f'(y^*)\,u$ pour $u=y-y^*$ ; le signe de $f'(y^*)$ décide (p.3).

## Faits, chiffres, dates, formules
- Pour $f(y)=r\,y(1-y/K)$ on a $f'(y)=r\left(1-\frac{2y}{K}\right)$, donc $f'(0)=r>0$ (instable) et $f'(K)=-r<0$ (stable) (p.3).
- Solution explicite pour $y(0)=y_0>0$ : $$y(t)=\frac{K}{1+\left(\frac{K}{y_0}-1\right)e^{-rt}}$$ (p.4).
- Pour un système $\dot{\mathbf{x}}=\mathbf{F}(\mathbf{x})$ la stabilité se lit sur les valeurs propres de la jacobienne $J=\begin{pmatrix}\partial_x F_1 & \partial_y F_1\\ \partial_x F_2 & \partial_y F_2\end{pmatrix}$ : toutes de partie réelle négative $\Rightarrow$ stable (p.5).
- Le temps caractéristique de retour à l'équilibre stable est $1/r$ (p.4).

## Schémas
- p.3 : le portrait de phase de $y\mapsto f(y)$ est une parabole qui s'annule en $0$ et $K$ ; la flèche pointe vers $K$ entre les deux racines.

## Pièges et controverses
- Ne pas confondre $r$ (taux par individu) et $r\,y$ (taux total) (p.2).
- $f'(y^*)=0$ : la linéarisation ne décide pas, il faut un terme d'ordre supérieur (p.3).
