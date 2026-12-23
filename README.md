# ToxGuard: платформа дописів з ML-модерацією та апеляціями

Проєкт з дисципліни «Технологія блокчейн та машинне навчання», тема 9. ЛР1-ЛР4 є етапами одного проєкту.

Дописи зберігаються поза ланцюгом (PostgreSQL), у ланцюгу лише хеш тексту з сіллю. Модель токсичності
приховує образливі дописи, оракул записує рішення разом з ідентифікатором моделі в контракт. Автор може
оскаржити рішення: вносить заставу, справу вирішує журі з інших користувачів голосуванням commit-reveal.
Якщо журі стає на бік автора, допис відновлюється, застава повертається, а рішення моделі в ланцюгу
позначається помилковим, тож кожен може порахувати частку помилок кожної версії моделі.

## Структура

```
contracts/   Solidity: PostRegistry, ModerationEngine, AppealCourt (ЛР2)
oracle/      сервіс-оракул: подія -> модель -> транзакція (ЛР3)
api/         FastAPI: збереження текстів, перевірка цілісності (ЛР3)
ml/          конвеєр даних, навчання LR / LightGBM / DistilBERT, ONNX, ML-сервіс (ЛР3)
common/      спільний код api і oracle: моделі БД, web3-обгортка контрактів
frontend/    інтерфейс: JS + ethers 6 без збірки, MetaMask або тестові акаунти Hardhat (ЛР3)
tests/       pytest: API, оракул, дрейф; tests/e2e: сценарій у браузері через DevTools Protocol
experiments/ стенди вимірювань ЛР4, сирі результати (results/*.json) і графіки (figures/)
notebooks/   01_eda.ipynb: аналіз даних і базова модель (ЛР1)
docs/        UML-діаграми, ADR
reports/     графіки і метрики
data/raw/    дані Jigsaw (не в git)
```

## Дані

Jigsaw Toxic Comment Classification Challenge (Kaggle, 2018), тексти Wikipedia Talk під ліцензією CC BY-SA 3.0.
Завантаження копії з HuggingFace (близько 134 МБ):

```
mkdir -p data/raw && cd data/raw
for f in train.csv test.csv test_labels.csv; do
  curl -L -o $f https://huggingface.co/datasets/thesofakillers/jigsaw-toxic-comment-classification-challenge/resolve/main/$f
done
```

## Аналіз даних

```
pip install -r requirements.txt
python notebooks/make_eda.py
```

Скрипт збирає і виконує `notebooks/01_eda.ipynb`, графіки зберігаються в `reports/figures`.

## Діаграми

UML-діаграми проєкту лежать у `docs/uml`.

## Запуск усієї системи (ЛР3)

Потрібні Docker Desktop і файл моделі `ml/artifacts/serve/` (створює конвеєр нижче).

```
docker compose up --build
```

Піднімаються PostgreSQL, вузол Hardhat (порт 8545), одноразовий deployer (розгортає контракти з фазами апеляції по 2 хв і
реєструє modelId = sha256(model.onnx)), ML-сервіс (8001), API з інтерфейсом (http://localhost:8000, документація
http://localhost:8000/docs) і оракул. У локальній мережі інтерфейс пропонує тестові акаунти Hardhat: #0 адміністратор,
#1 оракул, #2 автор, #3-#7 присяжні. Для MetaMask додайте мережу http://localhost:8545, chainId 31337.
Повторний `docker compose up` контракти не перерозгортає: deployer перевіряє, що за адресами з
`deployments/localhost.json` уже є код (`scripts/deployed.js`). Почати з чистого стану: `docker compose down -v`.

Без Docker: `npx hardhat node`, потім `npm run deploy:local && npm run model:local` у contracts, далі

```
uvicorn ml.service.app:app --port 8001
RPC_URL=http://127.0.0.1:8545 DEPLOYMENT_FILE=contracts/deployments/localhost.json uvicorn api.app.main:app --port 8000
RPC_URL=... DEPLOYMENT_FILE=... ORACLE_PRIVATE_KEY=<ключ оракула> python -m oracle.service
```

Без `DATABASE_URL` сервіси працюють із SQLite `toxguard.db`.

## ML-конвеєр

```
python -m ml.pipeline            # дані -> LR -> LightGBM -> DistilBERT -> ONNX -> графіки -> дрейф
python -m ml.pipeline lr lgbm    # пропустити кроки
```

seed 42 скрізь; результати в `ml/reports/*.json`, графіки в `ml/reports/figures`, картка моделі в `docs/model_card.md`.

```
python -m ml.train_lgbm --repair # перенавчити лише моделі рідкісних міток LightGBM
```

## Тести

```
python -m pytest tests          # API, оракул, дрейф
cd contracts && npx hardhat test
```

Наскрізний сценарій у браузері (Edge або Chrome без вікна, керування через DevTools Protocol), при запущеному стенді:

```
python -m tests.e2e.run main       # публікація, рішення, апеляція, журі, відновлення; знімки в tests/e2e/out/shots
python -m tests.e2e.seed 60        # 60 тестових коментарів і один допис з підміненим текстом
python -m tests.e2e.run neg        # пауза без ролі, аномальний ввід
python -m tests.e2e.run views 62   # підмінений текст, аудит, моніторинг, адміністрування
python -m tests.e2e.seed --masked  # потік замаскованих коментарів для дрейфу
```

## Експерименти (ЛР4)

Усі вимірювання повторюються щонайменше 5 разів, результат кожного пишеться в `experiments/results/<назва>.json`
разом з часом і процесором, графіки будуються лише з цих файлів. Стенд (`docker compose up --build -d`) має бути запущений.

```
python -m experiments.chain_exp latency     # затримка підтвердження в Hardhat (блок на tx і блок кожні 12 с)
python -m experiments.chain_exp sepolia     # затримка в Sepolia; потрібен .env з SEPOLIA_RPC_URL і DEPLOYER_PRIVATE_KEY
python -m experiments.chain_exp micro       # межа кожного компонента окремо: ML, API, ланцюг
python -m experiments.chain_exp load        # 10, 50, 100, 200 одночасних користувачів, повний шлях
python -m experiments.chain_exp scenario    # головний сценарій з апеляцією, розклад часу за кроками
python -m experiments.central_exp           # те саме для сервера з SQLite без блокчейну (experiments/central)
python -m experiments.security_exp attacks  # 21 атака на стенд
python -m experiments.security_exp failures # зупинка оракула, ML, PostgreSQL; відхилена транзакція
python -m experiments.versions_exp publish v1   # дві версії моделі в ланцюгу на однакових даних (див. docstring)
python -m experiments.significance          # бутстреп і McNemar для моделей
python -m experiments.recalib               # поріг на половині тесту, перевірка на іншій (5 розбиттів)
python -m experiments.ml_exp robust         # стійкість до опечаток, leetspeak, пробілів
python -m experiments.ml_exp size_lr        # якість від обсягу даних
python -m experiments.ml_exp size_bert
python -m experiments.ml_exp adversarial    # змагальні приклади і захист нормалізацією
cd contracts && npx hardhat run scripts/exp-gas.js && node scripts/exp-cost.js && cd ..
python -m experiments.figures               # усі графіки
```

