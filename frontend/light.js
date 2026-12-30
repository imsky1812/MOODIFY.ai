/* =========================================================
   The drifting light behind every page.

   One wave pattern runs through a strip of colours (dark, deep edge, pale rim,
   core). A mood sets the colours, the drift speed and the shape, and every
   change glides from wherever the light is now, so nothing ever restarts.

   Behind words the colours are held down, which keeps white text readable.
   Mark an element with data-words and the light finds it by itself.

     Light.feel("steady")          change mood
     Light.push(x, y, vx, vy)      stir the light at a point on the screen
     Light.calm(true)              dimmer and slower, for reading
     Light.orb(0 to 1), orb(null)  gather into a ball of that size, let go again
=========================================================*/

// Which light fits a feeling? The words decide; if they say nothing clear, the score does.
function moodFor(emotion, score, risk) {
    if (risk === "HIGH") return "steady"; // nothing alarming on screen in a crisis
    const felt = { sadness: "heavy", fear: "anxious", anger: "restless", disgust: "restless", joy: "hopeful" }[emotion];
    if (felt) return felt;
    if (!Number.isFinite(score)) return null;
    return score <= 40 ? "heavy" : score > 75 ? "hopeful" : "steady";
}

const Light = (() => {
    // c: deep edge, pale rim, core, second core. pace: drift speed.
    // size: how tight the waves are. bend: how much they curl.
    const MOODS = {
        heavy: { c: ["#0a1f8f", "#8fc0ff", "#1f55f0", "#f0879f"], pace: 0.36, size: 0.82, bend: 0.8 },
        anxious: { c: ["#8a0f4b", "#ffab8a", "#ffa51f", "#ff3f6d"], pace: 1.15, size: 1.5, bend: 1.25 },
        restless: { c: ["#5e0b1c", "#8cc4f2", "#ff3d0c", "#ff7a2e"], pace: 1.35, size: 1.12, bend: 1.5 },
        steady: { c: ["#06494f", "#a5f2cf", "#12b981", "#39c6d6"], pace: 0.5, size: 0.92, bend: 0.9 },
        hopeful: { c: ["#1467b8", "#ffb0c2", "#ff8a3c", "#ff86b4"], pace: 0.72, size: 1.04, bend: 1.1 },
    };

    const VERTEX = `#version 300 es
in vec2 a; out vec2 u;
void main() { u = a * .5 + .5; gl_Position = vec4(a, 0, 1); }`;

    // A small hidden map of currents. Pushes are added, drift along and fade.
    const FLOW = `#version 300 es
precision highp float;
in vec2 u; out vec4 o;
uniform sampler2D prev; uniform vec4 hit[4]; uniform vec2 at[4]; uniform float asp, dt;
void main() {
    vec2 v = texture(prev, u).xy;
    v = texture(prev, u - v * dt * .55).xy * exp(-dt * 1.5);
    for (int i = 0; i < 4; i++) {
        vec2 d = (u - at[i]) * vec2(asp, 1.);
        float r = hit[i].z, k = exp(-dot(d, d) / (r * r));
        v += k * (hit[i].xy + hit[i].w * normalize(d + 1e-4) * min(1., length(d) / r * 1.6));
    }
    float l = length(v);
    o = vec4(l > 1. ? v / l : v, 0, 1);
}`;

    const PAINT = `#version 300 es
precision highp float;
in vec2 u; out vec4 o;
uniform sampler2D flow; uniform vec3 c[4]; uniform vec4 box; uniform vec2 bars, ball;
uniform float ph, size, bend, asp, lift, seed;
float hash(vec2 p) {
    vec3 q = fract(vec3(p.xyx) * .1031);
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}
void main() {
    vec2 s = (u - .5) * vec2(asp, 1.), v = texture(flow, u).xy;

    // calm is 1 behind words and behind the bars at the top and bottom
    vec2 d = max(abs(u - box.xy) - box.zw, 0.) * vec2(asp, 1.);
    float room = exp(-dot(d, d) * 13.);
    vec2 e = vec2(1. - u.y, u.y) / bars;
    float head = exp(-e.x * e.x * e.x * .42), foot = exp(-e.y * e.y * e.y * .42);
    float calm = 1. - (1. - room) * (1. - foot) * (1. - head);

    vec2 p = (s / max(.75, min(asp, 1.35))) * size * 2.5 - v * .62 + vec2(.9, .35);
    for (float i = 1.; i < 4.; i++)
        p += bend * .6 / i * sin(p.yx * (.85 + i * .42) + vec2(ph * .31 + i * 1.7, -ph * .27 + i * 2.9));
    float a = .5 + .5 * sin(p.x * 1.25 + p.y * .8 + ph * .18);
    float b = .5 + .5 * sin(p.y * 1.3 - p.x * .45 - ph * .13 + 2.);
    float f = a * .8 + b * .32 + length(v) * .14 - room * .08;

    // the ball: x is how far the light has gathered, y is its size
    float R = (.17 + .27 * ball.y) * min(1., .55 + asp * .5);
    f = mix(f, 1.02 - .58 * length(s - v * .1) / R + (a - .5) * .22, ball.x);
    f += (lift - 1.) * .6;

    vec3 rich = vec3(1. + 2.3 * calm); // towards words, colours get deeper in hue, not just darker
    vec3 k = c[0] * (.13 + .87 * smoothstep(-.04, .3, f));
    k = mix(k, pow(c[1], rich), smoothstep(.27, .42, f) * .9);
    k = mix(k, pow(mix(c[2], c[3], smoothstep(.2, .8, b)), vec3(1. + 1.05 * calm)), smoothstep(.38, .57, f));
    k *= mix(1., .8 + .4 * smoothstep(.55, 1.05, f), smoothstep(.45, .6, f));
    // a ceiling on brightness behind words
    k *= mix(1., pow(1. + pow(dot(k, vec3(.2126, .7152, .0722)) / .137, 4.), -.25), min(1., calm * 1.15));

    k = vec3(.0016, .0016, .0024) + k * min(lift, 1.15);
    k = pow(k, vec3(1. / 2.2));
    k += (hash(gl_FragCoord.xy + seed * 61.) - .5) * (.045 + .13 * dot(k, vec3(.33)));
    o = vec4(k, 1);
}`;

    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const linear = hex => [1, 3, 5].map(i => Math.pow(parseInt(hex.slice(i, i + 2), 16) / 255, 2.2));
    const flat = m => [...m.c.flatMap(linear), m.pace, m.size, m.bend];
    const GRID = [160, 100];

    const canvas = document.getElementById("light");
    const gl = canvas && canvas.getContext("webgl2", { alpha: false, antialias: false });

    let mood = MOODS[canvas?.dataset.mood] ? canvas.dataset.mood : "heavy";
    const now = flat(MOODS[mood]), speed = now.map(() => 0);
    let goal = now.slice();
    let phase = 11, lift = 0, calmed = 0, calmGoal = 0;
    const ball = [0, 0.3], ballGoal = [0, 0.3];
    const box = [0.3, 0.5, 0.3, 0.1];
    let boxGoal = box.slice(), looked = -1e9;
    let paint, current, maps, stirs = false, hits = [];
    let W = 1, H = 1, scale = 1, last = 0, active = 0, frames = [];

    function program(source) {
        const p = gl.createProgram();
        for (const [type, text] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, source]]) {
            const s = gl.createShader(type);
            gl.shaderSource(s, text);
            gl.compileShader(s);
            gl.attachShader(p, s);
        }
        gl.bindAttribLocation(p, 0, "a");
        gl.linkProgram(p);
        if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error("The light could not be compiled");
        const at = {};
        for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) {
            const { name } = gl.getActiveUniform(p, i);
            at[name.replace("[0]", "")] = gl.getUniformLocation(p, name);
        }
        return { p, at };
    }

    function setup() {
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        paint = program(PAINT);
        current = program(FLOW);

        const float = gl.getExtension("EXT_color_buffer_float") || gl.getExtension("EXT_color_buffer_half_float");
        maps = [0, 1].map(() => {
            const texture = gl.createTexture(), buffer = gl.createFramebuffer();
            gl.bindTexture(gl.TEXTURE_2D, texture);
            gl.texImage2D(gl.TEXTURE_2D, 0, float ? gl.RGBA16F : gl.RGBA8, ...GRID, 0, gl.RGBA,
                float ? gl.HALF_FLOAT : gl.UNSIGNED_BYTE, null);
            for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.LINEAR);
            for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE);
            gl.bindFramebuffer(gl.FRAMEBUFFER, buffer);
            gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
            gl.clearColor(0, 0, 0, 1);
            gl.clear(gl.COLOR_BUFFER_BIT);
            return { texture, buffer };
        });
        // Without fractional numbers the currents can't flow left or down, so leave them out
        stirs = !!float && gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    }

    function resize() {
        // A page that starts hidden reports a size of 0
        W = Math.max(innerWidth, 1);
        H = Math.max(innerHeight, 1);
        const ratio = Math.min(devicePixelRatio || 1, 1.5) * scale;
        canvas.width = Math.round(W * ratio);
        canvas.height = Math.round(H * ratio);
        looked = -1e9;
    }

    const visible = e => e.checkVisibility ? e.checkVisibility({ visibilityProperty: true }) : e.offsetParent !== null;

    // Where are the words? Checked a few times a second.
    function look(t) {
        if (t - looked < 120 || W < 9) return;
        looked = t;
        let L = W, T = H, R = 0, B = 0;
        document.querySelectorAll("[data-words]").forEach(e => {
            if (!e.firstChild || !visible(e)) return;
            const range = document.createRange();
            range.selectNodeContents(e);
            const text = range.getBoundingClientRect(), own = e.getBoundingClientRect();
            const l = Math.max(text.left, own.left, 0), r = Math.min(text.right, own.right, W);
            const top = Math.max(text.top, own.top, 0), bottom = Math.min(text.bottom, own.bottom, H);
            if (r - l < 2 || bottom - top < 2) return;
            L = Math.min(L, l); R = Math.max(R, r); T = Math.min(T, top); B = Math.max(B, bottom);
        });
        if (R <= L) return;
        boxGoal = [(L + R) / 2 / W, 1 - (T + B) / 2 / H,
            Math.max(0.02, (R - L) / 2 / W - 0.02), Math.max(0.02, (B - T) / 2 / H - 0.03)];
    }

    function step(dt, t) {
        const towards = rate => 1 - Math.exp(-dt * rate);
        for (let i = 0; i < now.length; i++) { // a spring with no bounce
            speed[i] += (9.6 * (goal[i] - now[i]) - 6.2 * speed[i]) * dt;
            now[i] += speed[i] * dt;
        }
        look(t);
        for (let i = 0; i < 4; i++) box[i] += (boxGoal[i] - box[i]) * towards(4);
        calmed += (calmGoal - calmed) * towards(2.2);
        lift += (1 - 0.2 * calmGoal - lift) * towards(1.9);
        ball[0] += (ballGoal[0] - ball[0]) * towards(1.8);
        ball[1] += (ballGoal[1] - ball[1]) * towards(7);
        if (!reduced.matches) phase += now[12] * (1 - 0.55 * calmed) * dt;

        if (!stirs) return;
        const at = new Float32Array(8), hit = new Float32Array(16);
        for (let i = 2; i < 16; i += 4) hit[i] = 1;
        hits.splice(0, 4).forEach((h, i) => { at.set(h.slice(0, 2), i * 2); hit.set(h.slice(2), i * 4); });
        gl.useProgram(current.p);
        gl.bindFramebuffer(gl.FRAMEBUFFER, maps[1].buffer);
        gl.viewport(0, 0, ...GRID);
        gl.bindTexture(gl.TEXTURE_2D, maps[0].texture);
        gl.uniform2fv(current.at.at, at);
        gl.uniform4fv(current.at.hit, hit);
        gl.uniform1f(current.at.asp, W / H);
        gl.uniform1f(current.at.dt, dt || 0.001);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        maps.reverse();
    }

    function draw() {
        const { p, at } = paint;
        gl.useProgram(p);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.viewport(0, 0, canvas.width, canvas.height);
        gl.bindTexture(gl.TEXTURE_2D, maps[0].texture);
        gl.uniform3fv(at.c, now.slice(0, 12));
        gl.uniform4fv(at.box, box);
        gl.uniform2f(at.bars, 96 / H, (W < 760 ? 122 : 96) / H);
        gl.uniform2fv(at.ball, ball);
        gl.uniform1f(at.ph, phase);
        gl.uniform1f(at.size, now[13]);
        gl.uniform1f(at.bend, now[14]);
        gl.uniform1f(at.asp, W / H);
        gl.uniform1f(at.lift, lift);
        gl.uniform1f(at.seed, reduced.matches ? 1 : Math.floor(last / 42) % 97);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
    }

    function loop(t) {
        requestAnimationFrame(loop);
        const gap = t - last;
        // Nobody has touched anything for a while: half the frames, to spare the battery
        if (t - active > 20000 && gap < 30) return;
        last = t;
        step(Math.min(gap, 50) / 1000, t);
        draw();

        // On slow graphics, draw fewer pixels. Decided once, from a steady stretch.
        if (scale === 1 && t - active < 20000 && gap < 200) {
            frames.push(gap);
            if (frames.length === 120) {
                if (frames.reduce((a, b) => a + b) / 120 > 40) { scale = 0.6; resize(); }
                frames = [];
            }
        }
    }

    function push(x, y, vx = 0, vy = 0, radius = 0.16, out = 0) {
        if (stirs && !reduced.matches && hits.length < 24) hits.push([x / W, 1 - y / H, vx, vy, radius, out]);
        wake();
    }
    const wake = () => { active = performance.now(); };

    function feel(name, x = W * 0.6, y = H * 0.5) {
        if (!MOODS[name] || name === mood) return;
        mood = name;
        goal = flat(MOODS[name]);
        push(x, y, 0, 0, 0.42, 0.85);
    }

    function calm(on) { calmGoal = on ? 1 : 0; wake(); }

    function orb(level) {
        ballGoal[0] = level === null ? 0 : 1;
        if (level !== null) ballGoal[1] = Math.max(0, Math.min(1, level));
        wake();
    }

    // Plain colour if the browser can't draw the light
    const fallBack = () => document.documentElement.classList.add("no-light");

    if (!gl) fallBack();
    else {
        try {
            setup();
            resize();
            addEventListener("resize", resize);
            canvas.addEventListener("webglcontextlost", e => e.preventDefault());
            canvas.addEventListener("webglcontextrestored", () => { setup(); resize(); });

            let px, py, pt = 0;
            const limit = v => Math.max(-0.34, Math.min(0.34, v));
            addEventListener("pointermove", e => {
                const t = performance.now();
                if (t - pt < 120) {
                    const s = 0.11 / Math.max(t - pt, 8);
                    push(e.clientX, e.clientY, limit((e.clientX - px) * s), limit((py - e.clientY) * s), 0.17);
                }
                px = e.clientX; py = e.clientY; pt = t;
            }, { passive: true });
            addEventListener("pointerdown", e => {
                if (!e.target.closest("button, a, input, select")) push(e.clientX, e.clientY, 0, 0, 0.3, 0.5);
            }, { passive: true });
            for (const type of ["keydown", "scroll"]) addEventListener(type, wake, { passive: true, capture: true });

            wake();
            requestAnimationFrame(t => { last = t; loop(t); });
        } catch (e) {
            console.error(e);
            fallBack();
        }
    }

    return {
        feel, push, calm, orb,
        get mood() { return mood; },
        // For checks: move time forward, or read what is behind some text
        skip(seconds) { for (let i = 0; i < seconds * 60; i++) step(1 / 60, performance.now() + 1e5 + i * 17); looked = -1e9; draw(); },
        behind(rect) {
            draw();
            const d = canvas.width / W, w = Math.max(1, Math.round(rect.width * d)), h = Math.max(1, Math.round(rect.height * d));
            const pixels = new Uint8Array(w * h * 4);
            gl.readPixels(Math.round(rect.left * d), Math.round((H - rect.bottom) * d), w, h, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
            return pixels;
        },
    };
})();
