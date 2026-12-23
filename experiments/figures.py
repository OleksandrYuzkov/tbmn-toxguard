"""Графіки ЛР4 з сирих результатів experiments/results/*.json.

python -m experiments.figures
Графік пропускається, якщо його експеримент ще не завершено.
"""
import json
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from experiments.common import FIGS, RESULTS

plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 150,
                     "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.8, "axes.axisbelow": True})
C = {"lr": "#8c8c8c", "lgbm": "#2a9d8f", "bert": "#3b5bdb", "onnx": "#9c36b5", "central": "#e8590c", "toxguard": "#3b5bdb",
     "v1": "#3b5bdb", "v2": "#e8590c"}
NAMES = {"lr": "TF-IDF + LR", "lgbm": "LightGBM", "bert": "DistilBERT", "onnx": "DistilBERT ONNX int8"}
DONE = []


def R(name):
    p = RESULTS / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def fig(name):
    def deco(fn):
        def run():
            try:
                f = fn()
            except FileNotFoundError:
                f = None
            if f is None:
                print("пропущено", name)
                return
            f.tight_layout()
            f.savefig(FIGS / f"{name}.png", bbox_inches="tight")
            plt.close(f)
            DONE.append(name)
            print("збережено", name)
        return run
    return deco


@fig("01_latency")
def latency():
    loc, sep = R("latency_local"), R("latency_sepolia")
    if not sep:
        return None
    data, labels = [], []
    if loc:
        for k, lab in (("automine", "Hardhat,\nблок на кожну tx"), ("interval12", "Hardhat,\nблок кожні 12 с")):
            data.append([x for s in loc["series"][k] for x in s])
            labels.append(lab)
    flat = [x for s in sep["series"] for x in s]
    data += [[x["inclusion_s"] for x in flat], [x["two_conf_s"] for x in flat]]
    labels += ["Sepolia,\nвключення в блок", "Sepolia,\n2 підтвердження"]
    f, ax = plt.subplots(figsize=(8, 4.2))
    ax.boxplot(data, widths=0.5, medianprops={"color": "#3b5bdb", "linewidth": 2}, flierprops={"markersize": 4})
    ax.set_xticks(range(1, len(labels) + 1), labels)
    ax.axhline(30, color="#c92a2a", linestyle="--", linewidth=1)
    ax.text(len(labels) + 0.45, 30.6, "NFR2: 30 с", color="#c92a2a", ha="right", fontsize=10)
    ax.set_ylabel("час від відправлення до підтвердження, с")
    ax.set_title(f"Затримка підтвердження транзакції (по {len(data[-1])} tx у кожній серії)")
    return f


@fig("02_gas_size")
def gas_size():
    g = R("gas")
    by = defaultdict(dict)
    for r in g["size"]:
        by[r["design"]][r["bytes"]] = r["gas"]
    f, ax = plt.subplots(figsize=(8, 4.2))
    for d, col, lab in (("hash", "#3b5bdb", "ToxGuard: у ланцюгу лише хеш"), ("text_on_chain", "#e8590c", "текст у сховищі контракту")):
        xs = sorted(by[d])
        ax.plot(xs, [by[d][x] for x in xs], marker="o", color=col, linewidth=2, label=lab)
    ax.axhline(30_000_000, color="#c92a2a", linestyle="--", linewidth=1)
    ax.text(16, 33_000_000, "ліміт блоку Ethereum, 30 млн", color="#c92a2a", fontsize=10)
    ax.set_xscale("log", base=2)
    ax.set_yscale("log")
    ax.set_xlabel("розмір тексту допису, байт")
    ax.set_ylabel("газ createPost")
    ax.set_title("Газ публікації від розміру тексту")
    ax.legend(frameon=False)
    return f


@fig("03_gas_records")
def gas_records():
    g = R("gas")
    rows = sorted([r for r in g["records"] if "submitDecision" in r], key=lambda r: r["records"])
    x = [r["records"] for r in rows]
    cp = [np.median([r["createPost"] for r in g["records"] if r["records"] == n]) for n in x]
    f, ax = plt.subplots(1, 2, figsize=(10, 4))
    ax[0].plot(x, cp, marker="o", color="#3b5bdb", linewidth=2, label="createPost (медіана 5 вимірів)")
    ax[0].plot(x, [r["submitDecision"] for r in rows], marker="s", color="#2a9d8f", linewidth=2, label="submitDecision")
    ax[0].set_ylim(0, 160_000)
    ax[0].set_xscale("log")
    ax[0].set_xlabel("дописів у реєстрі")
    ax[0].set_ylabel("газ транзакції")
    ax[0].set_title("Запис: сталий газ")
    ax[0].legend(frameon=False, loc="lower right")
    ax[1].plot(x, [r["getPostsByAuthor_estimate"] / 1e6 for r in rows], marker="o", color="#e8590c", linewidth=2)
    ax[1].set_xlabel("дописів одного автора (лін. шкала)")
    ax[1].set_ylabel("газ eth_estimateGas, млн")
    ax[1].set_title("Читання всіх дописів автора: лінійно")
    return f


@fig("04_gas_jurors")
def gas_jurors():
    g = R("gas")
    by, op = defaultdict(list), defaultdict(list)
    for r in g["jurors"]:
        by[r["jurors"]].append(r["resolve"])
        if "openAppeal" in r:
            op[r["jurors"]].append(r["openAppeal"])
    x = sorted(by)
    f, ax = plt.subplots(figsize=(7, 4.4))
    ax.plot(x, [np.mean(by[k]) / 1000 for k in x], marker="o", color="#3b5bdb", linewidth=2, label="resolve")
    if op:
        ax.plot(x, [np.mean(op[k]) / 1000 for k in x], marker="s", color="#e8590c", linewidth=2, label="openAppeal (жереб)")
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=2, frameon=False)
    ax.axvline(5, color="#8c8c8c", linestyle="--", linewidth=1)
    ax.text(5.2, ax.get_ylim()[1] * 0.95 if ax.get_ylim()[1] else 500, "maxJurors = 5 у робочій конфігурації", fontsize=10, va="top")
    ax.set_xlabel("присяжних у журі")
    ax.set_ylabel("газ, тис.")
    ax.set_title("Газ апеляції від розміру журі")
    return f


@fig("05_load")
def load():
    d = R("load")
    if not d:
        return None
    lv = d["levels"]
    runs = {int(k): v for k, v in d["runs"].items()}
    f, ax = plt.subplots(1, 2, figsize=(10, 4))
    thr = [[r["decisions_per_s"] for r in runs[n]] for n in lv]
    ax[0].errorbar(lv, [np.mean(t) for t in thr], yerr=[np.std(t) for t in thr], marker="o", color="#3b5bdb", capsize=4, linewidth=2)
    ax[0].set_xlabel("одночасних користувачів")
    ax[0].set_ylabel("рішень моделі в ланцюгу за секунду")
    ax[0].set_title("Пропускна здатність")
    p95 = [[r["end_to_end"]["p95"] for r in runs[n]] for n in lv]
    med = [[r["end_to_end"]["median"] for r in runs[n]] for n in lv]
    ax[1].errorbar(lv, [np.mean(t) for t in med], yerr=[np.std(t) for t in med], marker="o", color="#3b5bdb", capsize=4, linewidth=2, label="медіана")
    ax[1].errorbar(lv, [np.mean(t) for t in p95], yerr=[np.std(t) for t in p95], marker="s", color="#e8590c", capsize=4, linewidth=2, label="p95")
    ax[1].set_xlabel("одночасних користувачів")
    ax[1].set_ylabel("публікація -> рішення в ланцюгу, с")
    ax[1].set_title("Затримка")
    ax[1].legend(frameon=False)
    return f


@fig("06_load_components")
def load_components():
    d = R("load")
    if not d:
        return None
    lv = d["levels"]
    runs = {int(k): v for k, v in d["runs"].items()}
    comps = [("api_save", "API: збереження тексту", "#8c8c8c"), ("tx_send", "відправлення tx", "#74c0fc"),
             ("tx_confirm", "підтвердження tx", "#3b5bdb"), ("link", "API: зв'язок з postId", "#adb5bd"),
             ("oracle_wait", "оракул і модель", "#e8590c")]
    f, ax = plt.subplots(figsize=(8, 4.2))
    bottom = np.zeros(len(lv))
    for k, lab, col in comps:
        v = np.array([np.mean([r["components"][k]["median"] for r in runs[n]]) for n in lv])
        ax.bar([str(n) for n in lv], v, bottom=bottom, color=col, label=lab, edgecolor="white", linewidth=1.5, width=0.6)
        bottom += v
    ax.set_xlabel("одночасних користувачів")
    ax.set_ylabel("медіана часу етапу, с")
    ax.set_title("Де витрачається час під навантаженням")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    return f


@fig("07_scenario")
def scenario():
    d = R("scenario")
    if not d:
        return None
    by = defaultdict(list)
    order = []
    for run in d["runs"]:
        seen = defaultdict(float)
        for s in run["steps"]:
            seen[s["step"]] += s["s"]
        for k, v in seen.items():
            by[k].append(v)
            if k not in order:
                order.append(k)
    f, ax = plt.subplots(figsize=(8.5, 4.6))
    y = np.arange(len(order))
    ax.barh(y, [np.mean(by[k]) for k in order], xerr=[np.std(by[k]) for k in order], color="#3b5bdb", capsize=3, height=0.6)
    ax.set_yticks(y, order)
    ax.invert_yaxis()
    ax.set_xlabel("час, с (середнє з 5 прогонів, сумарно за всі однакові кроки)")
    ax.set_title("Головний сценарій: активний час кожного кроку")
    return f


@fig("08_models_ci")
def models_ci():
    s = R("significance")
    ks = ["lgbm", "lr", "bert", "onnx"]
    f, ax = plt.subplots(figsize=(7.5, 3.6))
    for i, k in enumerate(ks):
        m = s["models"][k]
        ax.errorbar(m["pr_auc"], i, xerr=[[m["pr_auc"] - m["ci95"][0]], [m["ci95"][1] - m["pr_auc"]]], fmt="o", color=C[k], capsize=5, markersize=8)
        ax.text(m["ci95"][1] + 0.004, i, f"{m['pr_auc']:.3f}".replace(".", ","), va="center", fontsize=10)
    ax.set_yticks(range(len(ks)), [NAMES[k] for k in ks])
    ax.set_xlabel(f"PR AUC (any) на тесті, 95 % ДІ бутстрепу ({s['bootstrap']} вибірок)")
    ax.set_title("Порівняння моделей, n = " + f"{s['n_test']:,}".replace(",", " "))
    ax.set_xlim(0.65, 0.86)
    return f


@fig("09_robust")
def robust():
    d = R("robust")
    if not d:
        return None
    kinds = [("typos", "опечатки (частка слів)"), ("leet", "leetspeak (частка літер)"), ("spacing", "пробіли між літерами (частка слів)")]
    f, ax = plt.subplots(1, 3, figsize=(12, 3.8), sharey=True)
    for a, (k, lab) in zip(ax, kinds):
        for m in ("lr", "bert"):
            rows = [r for r in d["runs"] if r["kind"] == k and r["model"] == m]
            lv = sorted({r["level"] for r in rows})
            vals = [[r["pr_auc"] for r in rows if r["level"] == x] for x in lv]
            a.errorbar(lv, [np.mean(v) for v in vals], yerr=[np.std(v) for v in vals], marker="o", color=C[m], capsize=3, linewidth=2, label=NAMES[m])
        a.set_xlabel(lab)
        a.set_title({"typos": "опечатки", "leet": "заміна літер", "spacing": "розрив слів"}.get(k, k))
    ax[0].set_ylabel("PR AUC (any)")
    ax[0].legend(frameon=False)
    f.suptitle("Стійкість до спотворень (n = " + f"{d['n']:,}".replace(",", " ") + f", {d['repeats']} повторів)")
    return f


@fig("10_data_size")
def data_size():
    lr, bert = R("size_lr"), R("size_bert")
    if not lr and not bert:
        return None
    f, ax = plt.subplots(figsize=(8, 4.2))
    for d, m in ((lr, "lr"), (bert, "bert")):
        if not d:
            continue
        ns = sorted({r["n"] for r in d["runs"]})
        vals = [[r["pr_auc"] for r in d["runs"] if r["n"] == n] for n in ns]
        ax.errorbar(ns, [np.mean(v) for v in vals], yerr=[np.std(v) for v in vals], marker="o", color=C[m], capsize=4, linewidth=2, label=NAMES[m])
    ax.set_xscale("log")
    ax.set_xlabel("навчальних текстів")
    ax.set_ylabel("PR AUC (any) на тесті")
    ax.set_title("Якість від обсягу навчальних даних")
    ax.legend(frameon=False)
    return f


@fig("11_central_latency")
def central_latency():
    c, s = R("central"), R("scenario")
    if not c or not s:
        return None
    f, ax = plt.subplots(figsize=(7, 4))
    data = [[r["active_s"] for r in c["scenario"]["runs"]], [r["active_s"] for r in s["runs"]]]
    ax.boxplot(data, widths=0.5, medianprops={"color": "#3b5bdb", "linewidth": 2})
    ax.set_xticks([1, 2], ["сервер + БД", "ToxGuard (Hardhat)"])
    ax.set_yscale("log")
    ax.set_ylabel("активний час сценарію, с (лог. шкала)")
    ax.set_title("Головний сценарій: централізоване рішення проти ToxGuard")
    return f


@fig("12_central_load")
def central_load():
    c, t = R("central"), R("load")
    if not c or not t:
        return None
    f, ax = plt.subplots(figsize=(8, 4.2))
    for d, key, lab in ((c["load"], "central", "сервер + БД"), (t["runs"], "toxguard", "ToxGuard")):
        lv = sorted(int(k) for k in d)
        vals = [[r["decisions_per_s"] for r in d[str(n)] if True] if str(n) in d else [r["decisions_per_s"] for r in d[n]] for n in lv]
        ax.errorbar(lv, [np.mean(v) for v in vals], yerr=[np.std(v) for v in vals], marker="o", color=C[key], capsize=4, linewidth=2, label=lab)
    ax.set_yscale("log")
    ax.set_xlabel("одночасних користувачів")
    ax.set_ylabel("рішень за секунду (лог. шкала)")
    ax.set_title("Пропускна здатність: централізоване рішення проти ToxGuard")
    ax.legend(frameon=False)
    return f


@fig("13_cost")
def cost():
    d = R("cost")
    nets = ["ethereum", "arbitrum", "polygon", "base", "optimism"]
    lab = {"ethereum": "Ethereum L1", "arbitrum": "Arbitrum One", "polygon": "Polygon PoS", "base": "Base", "optimism": "OP Mainnet"}
    vals = [[s["networks"][n]["monthUsd"] for s in d["samples"]] for n in nets]
    f, ax = plt.subplots(figsize=(8, 4))
    y = np.arange(len(nets))
    ax.barh(y, [np.mean(v) for v in vals], xerr=[np.std(v) for v in vals], color=["#e8590c"] + ["#3b5bdb"] * 4, capsize=3, height=0.6)
    for i, v in enumerate(vals):
        ax.text(np.mean(v) * 1.15, i, f"{np.mean(v):,.0f} $".replace(",", " "), va="center", fontsize=10)
    ax.set_xscale("log")
    ax.set_yticks(y, [lab[n] for n in nets])
    ax.invert_yaxis()
    ax.set_xlabel("USD на місяць (лог. шкала)")
    L = d["load"]
    ax.set_title(f"Вартість: {L['postsPerDay']} дописів на день, {L['appealShare'] * 100:.0f} % прихованих оскаржують")
    return f


@fig("14_adversarial")
def adversarial():
    d = R("adversarial")
    if not d:
        return None
    ms = [("lr", "TF-IDF + LR"), ("bert_v1", "DistilBERT 1.0.0"), ("bert_v2", "DistilBERT 1.1.0")]
    f, ax = plt.subplots(1, 2, figsize=(11, 4))
    ax[0].bar([m[1] for m in ms], [d["attacks"][k]["success_rate"] * 100 for k, _ in ms], color=["#8c8c8c", "#3b5bdb", "#e8590c"], width=0.55)
    ax[0].set_ylabel("успішних атак, %")
    ax[0].set_title(f"Атака на {d['n_texts']} прихованих коментарів (<= {d['max_edits']} слова)")
    ax[0].set_ylim(0, 100)
    x = np.arange(len(ms))
    raw = [d["defense"]["attack_on_bert_v1"][k]["caught_raw"] * 100 for k, _ in ms]
    nor = [d["defense"]["attack_on_bert_v1"][k]["caught_normalized"] * 100 for k, _ in ms]
    ax[1].bar(x - 0.18, raw, 0.34, color="#adb5bd", label="без захисту")
    ax[1].bar(x + 0.18, nor, 0.34, color="#3b5bdb", label="з нормалізацією тексту")
    ax[1].set_xticks(x, [m[1] for m in ms])
    ax[1].set_ylabel("знову спіймано, %")
    ax[1].set_title("Захист: приклади, підібрані проти DistilBERT 1.0.0")
    ax[1].set_ylim(0, 105)
    ax[1].legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    for i, k in enumerate(ms):
        v = d["attacks"][k[0]]["success_rate"] * 100
        ax[0].text(i, v + 2, f"{v:.0f} %", ha="center", fontsize=10)
    return f


@fig("15_versions")
def versions():
    d = R("versions")
    if not d:
        return None
    v = d["versions"]
    groups = [("clean", "recall"), ("clean", "fpr"), ("masked", "recall"), ("masked", "fpr")]
    lab = ["recall,\nзвичайні", "FPR,\nзвичайні", "recall,\nзамасковані", "FPR,\nзамасковані"]
    x = np.arange(len(groups))
    f, ax = plt.subplots(figsize=(8, 4))
    for i, (k, name) in enumerate((("v1", "1.0.0"), ("v2", "1.1.0"))):
        ax.bar(x + (i - 0.5) * 0.36, [v[k][p][m] * 100 for p, m in groups], 0.34, color=C[k], label=f"версія {name}")
    ax.set_xticks(x, lab)
    ax.set_ylabel("%")
    ax.set_title(f"Дві версії моделі в ланцюгу на тих самих {d['n_per_version']} дописах (з подій DecisionRecorded)")
    ax.legend(frameon=False)
    return f


@fig("16_failures")
def failures():
    d = R("failures")
    rows = [r for r in d["results"] if "recovery_s" in r]
    if not rows:
        return None
    f, ax = plt.subplots(figsize=(7.5, 3.2))
    lab = [r["failure"] for r in rows]
    y = np.arange(len(rows))
    ax.barh(y, [r["outage_s"] for r in rows], color="#adb5bd", height=0.5, label="сервіс недоступний")
    ax.barh(y, [r["recovery_s"] for r in rows], left=[r["outage_s"] for r in rows], color="#3b5bdb", height=0.5, label="рішення після відновлення")
    ax.set_yticks(y, lab)
    ax.set_xlabel("с")
    ax.set_title("Відмови: дописи чекають у Pending, втрат 0, дублікатів 0")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=2)
    return f


if __name__ == "__main__":
    FIGS.mkdir(parents=True, exist_ok=True)
    for fn in list(globals().values()):
        if callable(fn) and getattr(fn, "__name__", "") == "run":
            fn()
    print(len(DONE), "графіків")
