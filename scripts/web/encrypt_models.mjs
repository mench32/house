// Шифрует настоящую мебель (build/web/ikea/*.glb: диваны, кровати, стол, стулья) паролем для сайта: docs/private/*.bin + meta.json.
//   node scripts/web/encrypt_models.mjs [папка]        (по умолчанию docs/private)
// Пароль спрашивается в терминале, не показывается и нигде не сохраняется. Ключ — PBKDF2-SHA256, файлы — AES-256-GCM.
// Репозиторий публичный: зашифрованные файлы может скачать любой и подбирать пароль у себя → чем длиннее пароль, тем надёжнее
// (ограничения длины нет — со слов пользователя 2026-12-23).
import { webcrypto as wc } from 'node:crypto';
import { readFileSync, writeFileSync, readdirSync, mkdirSync, existsSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const SRC = join(ROOT, 'build/web/ikea'), OUT = resolve(process.argv[2] || join(ROOT, 'docs/private'));
const ITER = 1_000_000, enc = new TextEncoder();
const b64 = (u) => Buffer.from(u).toString('base64');

function ask(label) {                                      // ввод без показа на экране
  return new Promise((done, fail) => {
    const inp = process.stdin; let s = '';
    inp.setRawMode(true); inp.setEncoding('utf8'); inp.resume(); process.stdout.write(label);   // сначала скрыть ввод
    const on = (chunk) => {
      for (const ch of chunk) {
        if (ch === '\r' || ch === '\n') { inp.setRawMode(false); inp.pause(); inp.off('data', on); process.stdout.write('\n'); return done(s); }
        if (ch === '\u0003') { inp.setRawMode(false); process.stdout.write('\n'); return fail(new Error('отменено')); }
        if (ch === '\u007f' || ch === '\b') s = [...s].slice(0, -1).join(''); else if (ch >= ' ') s += ch;
      }
    };
    inp.on('data', on);
  });
}

async function main() {
  const files = existsSync(SRC) ? readdirSync(SRC).filter((f) => /^(sofa|fabric|item)_\w+\.glb$/.test(f)).sort() : [];
  if (!files.length) throw new Error('нет моделей в ' + SRC);
  let pass = process.env.MODELS_TEST_PASSWORD;               // только для автопроверки, в docs/ с ним писать нельзя
  if (pass && OUT.startsWith(join(ROOT, 'docs'))) throw new Error('MODELS_TEST_PASSWORD — не для docs/');
  if (!pass) {
    if (!process.stdin.isTTY) throw new Error('запустите в терминале: нужен ввод пароля');
    pass = await ask('Пароль для мебели: ');
    if (await ask('Ещё раз: ') !== pass) throw new Error('пароли не совпали');
  }
  pass = pass.normalize('NFKC').trim();
  if (!pass) throw new Error('пустой пароль');

  const salt = wc.getRandomValues(new Uint8Array(16));
  const base = await wc.subtle.importKey('raw', enc.encode(pass), 'PBKDF2', false, ['deriveKey']);
  const key = await wc.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: ITER }, base,
    { name: 'AES-GCM', length: 256 }, false, ['encrypt']);
  const seal = async (name, data) => {                     // 12 байт IV + шифртекст; имя файла тоже под защитой
    const iv = wc.getRandomValues(new Uint8Array(12));
    const c = await wc.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: enc.encode(name) }, key, data);
    return Buffer.concat([iv, Buffer.from(c)]);
  };
  mkdirSync(OUT, { recursive: true });
  for (const f of readdirSync(OUT)) if (f.endsWith('.bin')) rmSync(join(OUT, f));   // прежние — под старым ключом
  let size = 0;
  for (const f of files) {
    const n = f.replace(/\.glb$/, ''), c = await seal(n, readFileSync(join(SRC, f)));
    writeFileSync(join(OUT, n + '.bin'), c); size += c.length;
  }
  writeFileSync(join(OUT, 'meta.json'), JSON.stringify({ v: Date.now(), iterations: ITER, salt: b64(salt),
    check: b64(await seal('check', enc.encode('ok'))) }) + '\n');
  console.log(`Готово: ${files.length} файлов, ${(size / 1e6).toFixed(1)} МБ → ${OUT}`);
}
main().catch((e) => { console.error('Ошибка: ' + e.message); process.exit(1); });
