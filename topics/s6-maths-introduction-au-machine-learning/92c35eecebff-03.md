---
id: 92c35eecebff-03
title: "Test du chi-deux d'adéquation"
course: s6-maths-introduction-au-machine-learning
source: "S6 Maths - Introduction au machine learning/Complément probas - gaussienne multivariée/Cours 6 - Complément sur la Gaussienne multivariée.pdf"
pages: [5, 6]
tokens_est: 608
concepts: ["vecteur U_m", "loi asymptotique N(0, I_K - sqrt(p) sqrt(p)^T)", "distance du chi-deux entre deux lois discrètes", "statistique du chi-deux", "loi du chi-deux à K-1 degrés de liberté", "hypothèse nulle et alternative", "seuil de rejet"]
worker: haiku
reviewed_by: haiku-5.5
---

# Test du chi-deux d'adéquation
## À retenir
- Pour tester si une loi discrète est égale à une loi de référence $p_0$, on utilise la distance du chi-deux entre le vecteur des fréquences empiriques et $p_0$. (p.5)
- Sous $H_0$ (la loi est $p = p_0$), $m\,\chi^2(\hat p_m, p_0)$ converge en loi vers une loi du chi-deux à $K-1$ degrés de liberté ; sous $H_1$ ($p\neq p_0$), elle tend vers l'infini. (p.5)
- Le test du chi-deux consiste à choisir un seuil de rejet de $H_0$ selon les quantiles de la loi du chi-deux à $K-1$ degrés de liberté. (p.6)

## Définitions
- **vecteur $U_m$** : vecteur de coordonnées $\sqrt m\,(\hat p_k - p_k)/\sqrt{p_k}$ pour $k = 1,\dots,K$, où $m$ est le nombre d'observations. (p.5)
- **distance du chi-deux** entre deux lois discrètes $p$ et $q$ sur $\{1,\dots,K\}$ : $\chi^2(p,q)=\sum_{r=1}^K \dfrac{(p_r-q_r)^2}{q_r}$. (p.5)
- **statistique du chi-deux** pour un échantillon observé : $\chi^2(\hat p_m, p_0)=\sum_{r=1}^K \dfrac{(\hat p_r - p_{0,r})^2}{p_{0,r}}$. (p.5)
- **hypothèse nulle** $H_0 = \{p = p_0\}$ et **hypothèse alternative** $H_1 = \{p\neq p_0\}$. (p.5)

## Faits, chiffres, dates, formules
- Convergence : $U_m \xrightarrow{d} \mathcal U(0, I_K - \sqrt p\sqrt p^T)$ quand $m\to\infty$, où $\sqrt p = (\sqrt{p_1},\dots,\sqrt{p_K})$. (p.5)
- Sous $H_0$ : $m\,\chi^2(\hat p_m,p) \xrightarrow{d} \chi^2(K-1)$. (p.5)
- Sous $H_1$ : $m\,\chi^2(\hat p_m,p) \to \infty$ en probabilité. (p.5)
- La somme des carrés des coordonnées de $U_m$ sous $H_0$ suit une loi du chi-deux à $K-1$ degrés de liberté, car la matrice de covariance est de rang $K-1$. (p.5)

## Schémas
- Page 5 : notes manuscrites avec les formules de $U_m$ et de la distance du chi-deux. Aucun graphique. (p.5)
- Page 6 : seule une phrase de conclusion sur le choix des seuils de rejet. (p.6)

## Pièges et controverses

- Le test est asymptotique : il repose sur la convergence en loi quand $m$ tend vers l'infini. (p.5)
- Le degré de liberté est $K-1$ et non $K$. (p.5)
