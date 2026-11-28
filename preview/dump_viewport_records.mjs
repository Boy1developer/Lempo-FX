import { readFileSync } from "node:fs";
import { ParticleEngine } from "./preview.js";

const effect = JSON.parse(readFileSync(process.argv[2], "utf8"));
const engine = new ParticleEngine();
engine.loadEffect(effect);
const frames = [];
for (let frame = 0; frame < 60; frame++) {
  engine.update(1 / 60, 0, 0);
  const data = engine.writeFrame();
  frames.push({
    count: data.count,
    position: Array.from(data.position.subarray(0, data.count * 3)),
    age: Array.from(data.age.subarray(0, data.count)),
    shape: Array.from(data.shape.subarray(0, data.count)),
  });
}
process.stdout.write(JSON.stringify(frames));
