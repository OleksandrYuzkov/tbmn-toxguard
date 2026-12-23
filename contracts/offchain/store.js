const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { ethers } = require("ethers");

const DIR = path.join(__dirname, "store");

function hashOf(salt, text) {
  return ethers.solidityPackedKeccak256(["bytes32", "string"], [salt, text]);
}

function save(text, author) {
  fs.mkdirSync(DIR, { recursive: true });
  const id = crypto.randomUUID();
  const salt = ethers.hexlify(crypto.randomBytes(32));
  const record = { id, author, text, salt, hash: hashOf(salt, text), createdAt: new Date().toISOString() };
  fs.writeFileSync(path.join(DIR, `${id}.json`), JSON.stringify(record, null, 2));
  return { ...record, ref: ethers.id(id) };
}

function load(id) {
  const file = path.join(DIR, `${id}.json`);
  if (!fs.existsSync(file)) return null;
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

function findByRef(ref) {
  if (!fs.existsSync(DIR)) return null;
  for (const f of fs.readdirSync(DIR)) {
    const r = JSON.parse(fs.readFileSync(path.join(DIR, f), "utf8"));
    if (ethers.id(r.id) === ref) return r;
  }
  return null;
}

function forget(id) {
  const file = path.join(DIR, `${id}.json`);
  if (fs.existsSync(file)) fs.unlinkSync(file);
}

function verify(record) {
  return hashOf(record.salt, record.text) === record.hash;
}

module.exports = { DIR, hashOf, save, load, findByRef, forget, verify };
