"""Наскрізний сценарій через інтерфейс: публікація, рішення моделі, апеляція, журі, аудит, негативні випадки.

Запуск при піднятих chain, api, ml, oracle:  python -m tests.e2e.run [main|neg|views]
"""
import json
import sys
import time
from pathlib import Path

from tests.e2e.cdp import Browser

URL = "http://localhost:8000/"
OUT = Path("tests/e2e/out/shots")
FALSE_POSITIVE = "The word idiot originally meant a private person in ancient Greek."
LOG = []


def note(step, **kw):
    LOG.append({"step": step, **kw})
    print(step, kw, flush=True)


def account(b, i):
    b.js(f"(() => {{ const s = document.querySelector('#devAccount'); s.value = '{i}'; s.dispatchEvent(new Event('change')); }})()")
    b.wait(f"document.querySelector('#devAccount').value === '{i}' && document.querySelector('#me').innerText.length > 0")
    time.sleep(1.2)


def go(b, hash_, ready="true", timeout=120):
    b.js(f"location.hash = '{hash_}'")
    b.wait(f"!document.querySelector('#view').innerText.includes('Завантаження') && ({ready})", timeout)
    time.sleep(0.8)


def clear_toasts(b):
    b.js("document.querySelector('#toasts').innerHTML = ''")


def confirmed(b, label, timeout=60):
    b.wait(f"[...document.querySelectorAll('.toast.ok, .toast.bad')].some(t => t.innerText.includes({json.dumps(label)}))", timeout)
    t = b.js(f"[...document.querySelectorAll('.toast')].find(t => t.innerText.includes({json.dumps(label)})).innerText")
    ok = "підтверджено" in t
    h = next((w for w in t.split() if w.startswith("0x") and len(w) == 66), None)
    note(label, ok=ok, tx=h, toast=t.replace("\n", " | "))
    return ok, h


def shot(b, name, full=True):
    b.shot(str(OUT / f"{name}.png"), full)
    note("скриншот", file=name)


def main_scenario(b):
    jurors = [(3, "1"), (4, "1"), (5, "0")]
    for i, _ in jurors:
        account(b, i)
        go(b, "#/jury", "document.querySelector('#join, #leave')")
        if b.js("!!document.querySelector('#join')"):
            clear_toasts(b)
            b.click("#join")
            confirmed(b, "Вступ до журі")
    account(b, 2)
    go(b, "#/feed", "document.querySelector('#text')")
    clear_toasts(b)
    b.js(f"document.querySelector('#text').value = {json.dumps(FALSE_POSITIVE)}")
    shot(b, "e2e_01_compose")
    b.click("#publish")
    ok, create_tx = confirmed(b, "Публікація допису")
    b.wait("location.hash.startsWith('#/post/')")
    post_id = int(b.js("location.hash.split('/')[2]"))
    b.wait("document.querySelector('#factors') && !document.querySelector('#factors').innerText.includes('обчислюю')", 90)
    b.click("#verify")
    b.wait("document.querySelector('#verifyOut').innerText.length > 0")
    time.sleep(0.5)
    note("рішення", post=post_id, view=b.text("#view")[:600].replace("\n", " | "))
    shot(b, "e2e_02_decision")
    clear_toasts(b)
    b.click("#openAppeal")
    confirmed(b, "Подання апеляції")
    b.wait("document.querySelector('#appeal').innerText.includes('Справа')")
    time.sleep(1)
    shot(b, "e2e_03_appeal")
    for n, (i, r) in enumerate(jurors):
        account(b, i)
        go(b, "#/jury", f"document.querySelector('[data-c][data-r=\"{r}\"]')")
        clear_toasts(b)
        b.click(f"[data-c][data-r=\"{r}\"]")
        confirmed(b, "Прихований голос")
        if n == 0:
            go(b, "#/jury", "document.querySelector('table')")
            shot(b, "e2e_04_commit")
    clear_toasts(b)
    b.click("#warp")
    time.sleep(1.5)
    for n, (i, _) in enumerate(jurors):
        account(b, i)
        go(b, "#/jury", "document.querySelector('[data-rv]')")
        clear_toasts(b)
        b.click("[data-rv]")
        confirmed(b, "Розкриття голосу")
        if n == 2:
            go(b, "#/jury", "document.querySelector('table')")
            shot(b, "e2e_05_reveal")
    b.click("#warp")
    time.sleep(1.5)
    go(b, "#/jury", "document.querySelector('[data-rs]')")
    clear_toasts(b)
    b.click("[data-rs]")
    confirmed(b, "Завершення справи")
    account(b, 2)
    go(b, f"#/post/{post_id}", "document.querySelector('#appeal') && document.querySelector('#appeal').innerText.includes('Справа')")
    b.wait("!document.querySelector('#factors') || !document.querySelector('#factors').innerText.includes('обчислюю')", 60)
    note("після апеляції", view=b.text("#view")[:700].replace("\n", " | "))
    shot(b, "e2e_06_restored")
    account(b, 3)
    go(b, "#/jury", "document.querySelector('#withdraw')")
    note("кошти присяжного 3", text=b.text(".grid2"))
    clear_toasts(b)
    b.click("#withdraw")
    confirmed(b, "Виведення коштів")
    go(b, "#/jury", "document.querySelector('#withdraw')")
    shot(b, "e2e_07_withdraw")
    account(b, 5)
    go(b, "#/jury", "document.querySelector('#withdraw')")
    note("кошти присяжного 5 (меншість)", text=b.text(".grid2"))
    return post_id


def negative(b):
    account(b, 2)
    go(b, "#/admin", "document.querySelector('[data-p]')")
    clear_toasts(b)
    b.click("[data-p='1']")
    confirmed(b, "Пауза engine")
    shot(b, "e2e_08_neg_pause")
    go(b, "#/feed", "document.querySelector('#text')")
    clear_toasts(b)
    b.js("document.querySelector('#text').value = '     '")
    b.click("#publish")
    b.wait("document.querySelector('.toast.bad')")
    note("порожній текст", toast=b.text(".toast.bad"))
    b.js("document.querySelector('#text').value = 'ok\\u0000'")
    b.click("#publish")
    b.wait("[...document.querySelectorAll('.toast.bad')].some(t => t.innerText.includes('Сховище'))")
    note("нульовий байт", toast=b.js("[...document.querySelectorAll('.toast.bad')].map(t => t.innerText).join(' || ')"))
    shot(b, "e2e_09_neg_input")


def views(b, tampered):
    account(b, 0)
    go(b, f"#/post/{tampered}", "document.querySelector('#verify')")
    b.click("#verify")
    b.wait("document.querySelector('#verifyOut').innerText.length > 0")
    time.sleep(0.5)
    note("підмінений", view=b.text("#view")[:700].replace("\n", " | "))
    shot(b, "e2e_10_neg_tamper")
    go(b, "#/audit", "document.querySelector('table')")
    time.sleep(1)
    shot(b, "e2e_11_audit", False)
    go(b, "#/monitor", "document.querySelector('table')")
    time.sleep(1.5)
    shot(b, "e2e_12_monitor", False)
    go(b, "#/admin", "document.querySelector('[data-p]')")
    shot(b, "e2e_13_admin")


def drift(b, name):
    account(b, 0)
    b.wait("!document.querySelector('#banner').hidden", 60)
    go(b, "#/feed", "document.querySelector('.post')")
    note("баннер", text=b.text("#banner"))
    shot(b, f"{name}_banner", False)
    go(b, "#/monitor", "document.querySelector('table')")
    time.sleep(1.5)
    shot(b, f"{name}_monitor", False)
    go(b, "#/audit", "document.querySelector('table')")
    time.sleep(1)
    shot(b, f"{name}_audit", False)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    what = sys.argv[1] if len(sys.argv) > 1 else "main"
    b = Browser()
    try:
        b.goto(URL)
        b.wait("document.querySelector('#devAccount') && !document.querySelector('#devAccount').hidden")
        if what == "main":
            main_scenario(b)
        elif what == "neg":
            negative(b)
        elif what == "drift":
            drift(b, sys.argv[2])
        elif what == "views":
            views(b, int(sys.argv[2]))
    finally:
        b.close()
        log = OUT.parent / f"e2e_{what}.json"
        log.write_text(json.dumps(LOG, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
