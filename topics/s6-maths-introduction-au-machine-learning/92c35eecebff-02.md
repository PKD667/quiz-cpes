---
id: 92c35eecebff-02
title: "Théorème central limite multivarié et vecteur multinomial"
course: s6-maths-introduction-au-machine-learning
source: "S6 Maths - Introduction au machine learning/Complément probas - gaussienne multivariée/Cours 6 - Complément sur la Gaussienne multivariée.pdf"
pages: [3, 4]
tokens_est: 640
concepts: ["loi des grands nombres multivariée", "théorème central limite multivarié", "loi multinomiale", "fréquences empiriques", "covariance du vecteur multinomial"]
worker: haiku
reviewed_by: haiku-5.5
---

# Théorème central limite multivarié et vecteur multinomial
## À retenir
- Le théorème central limite et la loi des grands nombres se généralisent à plusieurs dimensions : pour $X_1,\dots,X_n$ vecteurs i.i.d. dans $\mathbb R^d$ à covariance bornée, la moyenne empirique converge vers $\mu$ et son écart rescalé converge vers une gaussienne de covariance $\Sigma$. (p.3)
- Le vecteur des fréquences empiriques d'une loi multinomiale est une moyenne de vecteurs i.i.d. : on applique le TCL multivarié pour obtenir sa loi asymptotique. (p.3, p.4)
- La covariance des vecteurs $Z_i$ de la loi multinomiale s'écrit $\mathrm{diag}(p) - pp^T$. (p.4)

## Définitions
- **loi des grands nombres multivariée** : la moyenne empirique $\bar X_n$ converge vers $\mu = \mathbb E[X]$. (p.3)
- **théorème central limite multivarié** : $\sqrt n(\bar X_n - \mu)$ converge en loi vers $\mathcal N(0,\Sigma)$, avec $\Sigma = \mathbb E[(X-\mu)(X-\mu)^T]$. (p.3)
- **loi multinomiale** sur $K$ modalités de probabilités $p_1,\dots,p_K$ ; $N_k$ désigne le nombre de fois où l'événement $k$ a été observé. (p.3)
- **vecteur des fréquences empiriques** $\hat p = (\hat p_1,\dots,\hat p_K)$ avec $\hat p_k = N_k/n$. (p.3)

## Faits, chiffres, dates, formules
- Pour $\hat p = (\hat p_1,\dots,\hat p_K)$ et $p=(p_1,\dots,p_K)$, la covariance du vecteur $Z = (1_{X=1},\dots,1_{X=K})$ est $\mathrm{Cov}(Z)=\mathrm{diag}(p) - pp^T$. (p.4)
- Écriture : $\hat p = \frac1n \sum_{i} Z_i$ où les $Z_i$ sont i.i.d. avec $\mathbb E[Z_i]=p$. (p.4)
- Théorème central limite appliqué : $\sqrt n(\hat p - p)$ converge en loi vers $\mathcal N(0, \mathrm{diag}(p)-pp^T)$. (p.4)
- Pour $n$ échantillons i.i.d. et $K$ modalités, la loi du vecteur $\hat p$ est étudiée à partir de la quantité $\sqrt n (\hat p - p)$. (p.3)

## Schémas
- Aucune figure sur ces pages ; le raisonnement est écrit à la main sous forme de calculs de covariance et de matrices. (p.3, p.4)

## Pièges et controverses

- La covariance du vecteur multinomial est de rang $K-1$ (les composantes somment à 1), ce qui explique le nombre de degrés de liberté du test du chi-deux. (p.4)
