# ToxGuard: контракти (ЛР2)

Три контракти платформи дописів з ML-модерацією та апеляціями.

| Контракт | Що робить |
|---|---|
| `PostRegistry` | дописи (хеш тексту з сіллю, автор, стан), скінченний автомат станів, репутація, перевірка цілісності |
| `ModerationEngine` | реєстр моделей, рішення оракула (ймовірність, мітки, modelId, хеш входу), підпис EIP-712, статистика помилок |
| `AppealCourt` | застава автора, журі із заставою, commit-reveal, штрафи, pull-виплати |

Ролі: `DEFAULT_ADMIN_ROLE`, `PAUSER_ROLE`, `MODERATOR_ROLE` (контракти модерації й апеляцій), `ORACLE_ROLE`, `APPEALS_ROLE`.

## Запуск

```
npm ci
npm test              # 89 тестів, з них 3 фазинг-тести і 2 тести газу
npm run coverage      # покриття
npm run gas           # таблиця газу в reports/gas.txt і порівняння оптимізацій
```

Локальна мережа (у другому терміналі `npm run node`):

```
npm run deploy:local
npm run seed:local        # 6 дописів у сховищі offchain/store і 5 присяжних
npm run oracle:local      # заглушка оракула: подія -> текст -> перевірка хешу -> рішення
npm run scenario:local    # головний сценарій теми
npm run integrity:local   # справжній і підмінений текст
```

`ORACLE_MODE=eip712` змушує заглушку підписувати рішення EIP-712, а транзакцію подає релеєр.
`ORACLE_WATCH=1` запускає її в циклі.

## Sepolia

У `../.env` потрібні `SEPOLIA_RPC_URL`, `DEPLOYER_PRIVATE_KEY`, `ORACLE_PRIVATE_KEY` (може бути той самий) і `ETHERSCAN_API_KEY`.

```
npm run deploy:sepolia
npm run seed:sepolia
npm run oracle:sepolia
npm run scenario:sepolia
npm run verify
```

На Sepolia фази commit і reveal тривають по 5 хвилин, застава автора 0.001 ETH, присяжного 0.002 ETH.
Адреси записуються в `deployments/sepolia.json`.

## Позаланцюгове сховище

`offchain/store.js` зберігає текст і сіль у JSON-файлі (замінник PostgreSQL до ЛР3).
У контракт іде лише `keccak256(сіль || текст)` і `keccak256(id запису)` у події.
