const fs = require("fs");
const path = require("path");
const { network } = require("hardhat");
const store = require("../offchain/store");
const { contracts } = require("./common");

async function main() {
  const { registry, d } = await contracts();
  const events = await registry.queryFilter(registry.filters.PostCreated(), d.startBlock);
  const ev = events[events.length - 1];
  const rec = store.findByRef(ev.args.storageRef);
  const id = ev.args.postId;
  console.log(`мережа ${network.name}, допис ${id}, запис сховища ${rec.id}`);
  console.log(`хеш у ланцюгу:     ${ev.args.contentHash}`);
  console.log(`хеш справжнього:   ${store.hashOf(rec.salt, rec.text)}`);
  console.log(`справжній файл:    ${(await registry.verifyContent(id, rec.salt, rec.text)) ? "ПРОЙШОВ" : "НЕ ПРОЙШОВ"}`);

  const file = path.join(store.DIR, `${rec.id}.json`);
  const original = fs.readFileSync(file, "utf8");
  const tampered = { ...rec, text: rec.text.replace(/stupid idiot/i, "nice person") };
  fs.writeFileSync(file, JSON.stringify(tampered, null, 2));
  const loaded = store.load(rec.id);
  console.log(`підмінений текст:  "${loaded.text}"`);
  console.log(`хеш підміненого:   ${store.hashOf(loaded.salt, loaded.text)}`);
  console.log(`підмінений файл:   ${(await registry.verifyContent(id, loaded.salt, loaded.text)) ? "ПРОЙШОВ" : "НЕ ПРОЙШОВ"}`);
  fs.writeFileSync(file, original);
  console.log("справжній файл відновлено");
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
