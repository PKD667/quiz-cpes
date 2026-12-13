#!/usr/bin/env python3
"""Drive the real site in headless Chromium, assert what must hold, save screenshots.

Usage: shots.py BASE_URL OUT_DIR   (needs playwright + a Chromium: nix-shell -p 'python3.withPackages (p: [p.playwright])' playwright-driver.browsers)
Needs the fixture topic `fixture-ode-01` seeded (server/fixtures/seed.py).
Exit status is non-zero if any assertion fails; every failure is printed, never swallowed.
"""
import json, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

base, out = sys.argv[1].rstrip("/"), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
failures, notes = [], []


def check(cond, msg):
    (notes if cond else failures).append(("ok   " if cond else "FAIL ") + msg)


def run(pw, name, viewport, scheme):
    b = pw.chromium.launch()
    ctx = b.new_context(viewport=viewport, color_scheme=scheme, locale="fr-FR")
    page = ctx.new_page()
    errors, foreign = [], []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: foreign.append(r.url) if not r.url.startswith(base) and not r.url.startswith("data:") else None)
    shot = lambda n: page.screenshot(path=str(out / f"{name}-{n}.png"), full_page=True)

    page.goto(base + "/")
    page.wait_for_selector(".course")
    check(page.locator("h1").inner_text() == "Cours", f"{name}: catalogue has a single functional title")
    check(page.locator(".tag-line, .hero").count() == 0, f"{name}: no tagline or conversational hero")
    page.locator(".course summary").first.click()
    shot("01-home")
    check(page.locator(".topic").count() >= 1, f"{name}: topics listed")
    page.fill(".search", "logistique")
    check(page.locator(".topic").count() == 1, f"{name}: search narrows to the fixture topic")
    page.fill(".search", "")

    # study file with maths
    page.goto(base + "/#/fiche/fixture-ode-01")
    page.wait_for_selector(".doc .katex")
    shot("02-fiche")
    check(page.locator(".doc .katex").count() >= 8, f"{name}: fiche renders LaTeX ({page.locator('.doc .katex').count()} formulas)")
    check(page.locator(".doc .katex-display").count() >= 1, f"{name}: display math in fiche")
    check(page.locator(".doc .katex-error").count() == 0, f"{name}: no broken formula in the fiche")

    # quiz on the fixture topic
    page.goto(base + "/#/t/fixture-ode-01/Fixture")
    page.wait_for_selector(".prompt")
    shot("03-q1")
    page.keyboard.press("Enter")            # nothing selected: must not count as an answer
    page.wait_for_timeout(300)
    check(page.locator(".result").count() == 0, f"{name}: Enter with nothing selected does nothing")
    check(page.locator(".progress .count").inner_text().startswith("Question 1 sur 5"), f"{name}: French progress label")
    check(page.locator("button.primary", has_text="Valider").is_disabled(), f"{name}: 'Valider' disabled until an answer is chosen")
    check(page.locator(".prompt .katex").count() >= 2, f"{name}: q1 prompt has LaTeX")
    check(page.locator(".figure svg").count() == 1, f"{name}: q1 figure rendered inline")
    check(page.locator(".figure svg text").count() >= 3, f"{name}: q1 figure keeps its text labels")
    check(page.locator(".option .katex").count() >= 2, f"{name}: options render LaTeX")
    page.keyboard.press("1")
    check(page.locator(".option.sel").count() == 1, f"{name}: key '1' selects option 1")
    page.keyboard.press("Enter")
    page.wait_for_selector(".result")
    shot("04-q1-checked")
    check(page.locator(".option.good").count() == 1, f"{name}: correct option highlighted")
    check(page.locator(".result.ok").count() == 1, f"{name}: right answer reads as right")
    check(page.locator(".evidence").count() == 1, f"{name}: evidence quote shown")
    check(page.locator(".evidence .katex").count() >= 1, f"{name}: LaTeX inside the evidence quote is typeset")
    check(page.locator(".option.good .mark").inner_text().strip() == "✓", f"{name}: correct option carries a check mark")
    page.keyboard.press("Enter")

    # q2: multiple + matrix
    page.wait_for_selector(".hint")
    check("Plusieurs réponses" in page.locator(".hint").first.inner_text(), f"{name}: q2 flagged as multiple answers")
    check(page.locator(".option.multi").count() == 4, f"{name}: q2 options look like checkboxes")
    shot("05-q2")
    check(page.locator(".prompt .katex").count() >= 2 and page.locator(".prompt .katex-error").count() == 0, f"{name}: q2 matrix prompt renders without error")
    page.keyboard.press("2")   # wrong pick only
    page.keyboard.press("Enter")
    page.wait_for_selector(".result")
    shot("06-q2-checked")
    check(page.locator(".result.ko").count() == 1, f"{name}: wrong answer reads as wrong")
    check(page.locator(".option.bad").count() == 1 and page.locator(".option.good").count() == 3, f"{name}: q2 marks the wrong pick and the three good options")
    check(page.locator(".option.locked").first.evaluate("e => getComputedStyle(e).opacity") == "1", f"{name}: locked options keep full contrast")
    check(page.locator(".result strong").inner_text().startswith(("Réponse incorrecte", "1 proposition")), f"{name}: neutral French feedback")
    page.keyboard.press("Enter")

    # q3: input with display maths
    page.wait_for_selector(".text-input")
    check(page.locator(".prompt .katex-display").count() == 1, f"{name}: q3 display equation")
    page.fill(".text-input", "K")
    page.keyboard.press("Enter")
    page.wait_for_selector(".result")
    shot("07-q3-checked")
    check(page.locator(".result.ok").count() == 1, f"{name}: short answer 'K' accepted")
    page.keyboard.press("Enter")

    # q4: arrows figure; q5: broken formula contained
    page.wait_for_selector(".figure svg")
    check(page.locator(".figure svg marker").count() == 1, f"{name}: q4 figure with arrow marker survives")
    shot("08-q4")
    page.keyboard.press("1"); page.keyboard.press("Enter"); page.wait_for_selector(".result"); page.keyboard.press("Enter")
    page.wait_for_selector(".prompt")
    shot("09-q5-broken-formula")
    check(page.locator(".prompt .katex-error").count() >= 1, f"{name}: broken formula shown as error text, page alive")
    check(page.locator(".prompt .katex:not(:has(.katex-error))").count() >= 2, f"{name}: valid formulas next to the broken one still render")
    page.keyboard.press("1"); page.keyboard.press("Enter"); page.wait_for_selector(".result"); page.keyboard.press("Enter")
    page.wait_for_selector(".done")
    shot("10-done")
    check("À revoir" in page.inner_text(".done"), f"{name}: end screen lists the missed question")
    check("5 nouvelles questions" in page.inner_text(".done"), f"{name}: end screen offers a new series")
    page.wait_for_function("() => !document.querySelector('.bilan')?.innerText.includes('Synthèse en cours')", timeout=120000)
    bilan = page.inner_text(".bilan")
    check(len(bilan) > 80 and "Bilan" in bilan, f"{name}: end screen shows a written verdict ({len(bilan)} chars)")

    # a real course topic, questions written by the real model (generated beforehand)
    page.goto(base + "/#/t/3d3731d13e3f-03/Crises")
    page.wait_for_selector(".prompt", timeout=120000)
    shot("12-real-topic")
    check(page.locator(".prompt").inner_text().strip() != "", f"{name}: real topic shows a question")

    # progress persisted and shown on home
    page.goto(base + "/#/")
    page.wait_for_selector(".stats")
    stats = page.locator(".stats b").all_inner_texts()
    shot("11-home-after")
    check(stats[0] == "5", f"{name}: 5 questions counted as seen (got {stats})")
    check(page.get_by_role("button", name="Réviser").count() == 1, f"{name}: review shortcut offered (a wrong answer is due)")
    check(page.get_by_role("button", name="Reprendre").count() == 1, f"{name}: 'resume where you left off' offered")
    body = page.inner_text("body")
    english = [w for w in ("Loading", "Retry", "Try again", "Next question", "Check answer", "Submit", "Error", "topics") if w in body]
    check(not english, f"{name}: no English UI words on the home page {english}")

    ov = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    check(ov <= 0, f"{name}: no horizontal overflow ({ov}px)")
    check(not foreign, f"{name}: no request leaves the origin {foreign[:3]}")
    check(not errors, f"{name}: no console/page errors {errors[:3]}")
    b.close()


with sync_playwright() as pw:
    for name, vp, scheme in [("desktop-light", {"width": 1200, "height": 900}, "light"),
                             ("desktop-dark", {"width": 1200, "height": 900}, "dark"),
                             ("mobile-light", {"width": 390, "height": 800}, "light")]:
        try:
            run(pw, name, vp, scheme)
        except Exception as e:
            failures.append(f"FAIL {name}: scenario aborted: {type(e).__name__}: {str(e)[:300]}")

print("\n".join(notes + failures))
print(f"\n{len(notes)} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
