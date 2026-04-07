"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";

export default function ProjectScene() {
  const threeCubeRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!threeCubeRef.current) return;

    let w = threeCubeRef.current.clientWidth;
    let h = threeCubeRef.current.clientHeight;

    const scene = new THREE.Scene();

    const camera = new THREE.PerspectiveCamera(75, w / h, 0.01, 1000);
    camera.position.set(0, 0, 0);
    camera.lookAt(new THREE.Vector3());

    const renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
    });
    renderer.setPixelRatio(window.devicePixelRatio);
    renderer.setSize(w, h);
    renderer.setClearColor(0x000000, 1);

    const composer = new EffectComposer(renderer);
    const renderPass = new RenderPass(scene, camera);
    const bloomPass = new UnrealBloomPass(
      new THREE.Vector2(w, h),
      1.5,
      0.4,
      1.5,
    );
    composer.addPass(renderPass);
    composer.addPass(bloomPass);
    composer.addPass(new OutputPass());

    threeCubeRef.current.appendChild(renderer.domElement);

    const count1 = 50000;
    const count2 = 100000;

    const geometry_g = new THREE.BufferGeometry();
    const positions = [];
    const sizes = [];
    const shifts = [];
    for (let i = 0; i < count1 + count2; i++) {
      let theta = Math.random() * Math.PI * 2;
      let phi = Math.acos(Math.random() * 2 - 1);
      let angle = (Math.random() * 0.9 + 0.1) * Math.PI * 0.1;
      let strength = Math.random() * 0.9 + 0.1;
      shifts.push(theta, phi, angle, strength);

      let size = Math.random() * 1.5 + 0.5;
      sizes.push(size);

      if (i < count1) {
        let r = Math.random() * 0.5 + 9.5;
        let { x, y, z } = new THREE.Vector3()
          .randomDirection()
          .multiplyScalar(r);
        positions.push(x, y, z);
      } else {
        let r = 10;
        let R = 40;
        let rand = Math.pow(Math.random(), 1.5);
        let radius = Math.sqrt(R * R * rand + (1 - rand) * r * r);
        let { x, y, z } = new THREE.Vector3().setFromCylindricalCoords(
          radius,
          Math.random() * 2 * Math.PI,
          (Math.random() - 0.5) * 2,
        );
        positions.push(x, y, z);
      }
    }

    geometry_g.setAttribute(
      "position",
      new THREE.Float32BufferAttribute(positions, 3),
    );
    geometry_g.setAttribute(
      "aSize",
      new THREE.Float32BufferAttribute(sizes, 1),
    );
    geometry_g.setAttribute(
      "aShift",
      new THREE.Float32BufferAttribute(shifts, 4),
    );

    const vertexShader = /* GLSL */ `
  attribute float aSize;
  attribute vec4 aShift;

  uniform float uTime;

  varying vec3 vColor;

  const float PI = 3.141592653589793238;

  void main() {
      vec3 newPosition = position*1.0;
      float d = length(abs(newPosition) / vec3(40., 10., 40.)); // 中间黄色、外面紫色
      d = clamp(d, 0., 1.);
      
      vec3 color1 = vec3(227., 155., 0.);
      vec3 color2 = vec3(100., 50., 255.);

      vColor = mix(color1, color2, d) / 255.;

      vec3 transformed = newPosition;

      float theta = mod(aShift.x + aShift.z * uTime, PI * 2.);
      float phi = mod(aShift.y + aShift.z * uTime, PI * 2.);
      transformed += vec3(sin(phi) * cos(theta), cos(phi), sin(phi) * sin(theta)) * aShift.w;
      
      vec4 mvPosition = modelViewMatrix * vec4(transformed, 1.0);
      gl_PointSize = aSize * 50.0 / -mvPosition.z;
      gl_Position = projectionMatrix * mvPosition;
  }
`;

    const fragmentShader = /* GLSL */ `
  varying vec3 vColor;

  void main() {
    float d = length(gl_PointCoord.xy - 0.5);
    if (d > 0.5) discard;
    gl_FragColor = vec4(vColor, smoothstep(0.5, 0.1, d));
  }
`;

    const material_g = new THREE.ShaderMaterial({
      vertexShader,
      fragmentShader,
      uniforms: {
        uTime: { value: 0 },
      },
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthTest: false,
    });

    const mesh_g = new THREE.Points(geometry_g, material_g);
    mesh_g.rotation.order = "ZYX";
    mesh_g.rotation.z = 0.2;
    scene.add(mesh_g);

    function createTextCanvas(text: string, fontSize = 64, fontFamily = "Kai") {
      const getMetrics = () => {
        const canvasTemp = document.createElement("canvas");
        const ctxTemp: CanvasRenderingContext2D = canvasTemp.getContext("2d")!;

        ctxTemp.font = `${fontSize}px ${fontFamily}`;
        const metrics = ctxTemp.measureText(text);
        return {
          width: Math.ceil(metrics.width),
          descent: Math.ceil(
            metrics.actualBoundingBoxDescent || fontSize * 0.2,
          ),
          ascent: Math.ceil(metrics.actualBoundingBoxAscent || fontSize * 0.8),
          height: Math.ceil(
            (metrics.actualBoundingBoxAscent || fontSize * 0.8) +
              (metrics.actualBoundingBoxDescent || fontSize * 0.2),
          ),
        };
      };
      const { width, ascent, height } = getMetrics();
      const canvas = document.createElement("canvas");
      const ctx: CanvasRenderingContext2D = canvas.getContext("2d")!;

      canvas.width = width;
      canvas.height = height;
      ctx.font = `${fontSize}px ${fontFamily}`;

      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = "white";
      ctx.fillText(text, 0, ascent || fontSize * 0.8);

      return canvas;
    }

    const textCanvas = createTextCanvas(
      "404",
      Math.floor(window.innerWidth / 3),
    );
    const textTexture = new THREE.CanvasTexture(textCanvas);
    textTexture.needsUpdate = true;
    textTexture.minFilter = THREE.LinearFilter;
    textTexture.magFilter = THREE.LinearFilter;
    textTexture.generateMipmaps = false;

    function loadImageAsBackgroundTexture(
      imgSrc: string,
      targetWidth: number,
      targetHeight: number,
    ) {
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.crossOrigin = "anonymous";
        img.onload = () => {
          const canvas = document.createElement("canvas");
          canvas.width = targetWidth;
          canvas.height = targetHeight;
          const ctx: CanvasRenderingContext2D = canvas.getContext("2d")!;

          // cover
          const scaleX = targetWidth / img.width;
          const scaleY = targetHeight / img.height;
          const scale = Math.max(scaleX, scaleY);

          const w = img.width * scale;
          const h = img.height * scale;
          const x = (targetWidth - w) / 2;
          const y = (targetHeight - h) / 2;

          ctx.drawImage(img, x, y, w, h);

          const texture = new THREE.CanvasTexture(canvas);
          texture.needsUpdate = true;
          texture.minFilter = THREE.LinearFilter;
          texture.magFilter = THREE.LinearFilter;
          texture.generateMipmaps = false;

          resolve(texture);
        };
        img.onerror = reject;
        img.src = imgSrc;
      });
    }
    const bgTexture = null;
    const bgurl =
      "https://cdn.jsdelivr.net/gh/Timelordregeneration10/kilala-img-bed/YukinoshitaYukino.jpg";
    const setOnload = (url: string) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = async () => {
        // @ts-ignore
        uniforms.uBackground.value = await loadImageAsBackgroundTexture(
          bgurl,
          w,
          h,
        );
      };
      img.src = url;
    };
    setOnload(bgurl);

    const vertex = /* GLSL */ `
  varying vec2 vUv;

  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

    const fragment = /* GLSL */ `
uniform sampler2D uTextAlpha;
uniform sampler2D uBackground;
uniform float uTime;
uniform vec2 clickUvs[8];
uniform float clickTimes[8];
uniform float clickRadius;
uniform float waveFrequency;
uniform float waveSpeed;
uniform float waveAmplitude;
uniform float fadeSpeed;
uniform float ringSpeed;
uniform float strengthScale;
uniform float strengthMax;
uniform float brightnessMin;
uniform float brightnessMax;
uniform float aspectRatio;
uniform sampler2D waterturbulence;

varying vec2 vUv;


float setOpacity(float r, float g, float b, float tonethreshold) {
  float tone = (r + g + b) / 3.0;
  float alpha = 1.0;
  if(tone<tonethreshold) {
    alpha = 0.0;
  }
  return alpha;
}

#define FLAME_SAMPLE_RING 16
#define FLAME_SAMPLE_RADIUS 0.012
float samplePointAround(vec2 uv) {
  float s = texture2D(uTextAlpha, uv).a;
  const float twoPi = 6.28318530718;
  for (int i = 0; i < FLAME_SAMPLE_RING; i++) {
    float a = twoPi * (float(i) + 0.5) / float(FLAME_SAMPLE_RING);
    vec2 o = vec2(cos(a), sin(a)) * FLAME_SAMPLE_RADIUS;
    s += texture2D(uTextAlpha, uv + o).a;
  }
  return s / (float(FLAME_SAMPLE_RING) + 1.0);
}


void main() {

  float clickWave = 0.0;
  float shadeWave = 0.0;
  float totalWeight = 0.0;
  for (int i = 0; i < 8; i++) {
    float ct = clickTimes[i];
    if (ct > 0.0) {
      vec2 delta = vUv - clickUvs[i];
      delta.y /= aspectRatio;
      float d = length(delta);
      float waveNorm = sin(d * waveFrequency - (uTime - ct) * waveSpeed) * waveAmplitude;
      float waveSin = sin(d * waveFrequency - (uTime - ct) * waveSpeed);
      float fade = 1.0 - smoothstep(0.0, clickRadius, (uTime - ct) * fadeSpeed);
      float ring = smoothstep(clickRadius, 0.0, d - (uTime - ct) * ringSpeed);
      float w = fade * ring;
      clickWave += waveNorm * w;
      shadeWave += waveSin * w;
      totalWeight += w;
    }
  }
  float shade = totalWeight > 0.01 ? (shadeWave / totalWeight) * 0.5 + 0.5 : 0.5;
  float rippleFade = smoothstep(0.0, strengthMax, totalWeight);
  float strength = min(clickWave * strengthScale, strengthMax);
  vec2 effectUv = vUv + strength * vec2(sin(vUv.x), sin(vUv.y));


  vec2 frameUv = effectUv;
  vec2 movingvUv = vec2((sin((frameUv.x + 0.5)*12.5 - uTime*0.4)+1.0)/2.0, (cos((frameUv.y + 0.5)*3.5 - uTime*0.4)+1.0)/2.0);
  vec3 noiseForFrame = texture2D(waterturbulence,movingvUv).rgb;
  vec3 frameWithNoise = vec3(samplePointAround(frameUv))*noiseForFrame*4.4;
  float ifdiscard = setOpacity(frameWithNoise.r,frameWithNoise.g,frameWithNoise.b,0.2);
  if (ifdiscard == 0.0) {
    discard;
  }

  vec4 bgColor = texture2D(uBackground, effectUv);
  float brightnessMod = mix(brightnessMin, brightnessMax, shade);
  float brightness = mix(1.0, brightnessMod, rippleFade);
  gl_FragColor = vec4(bgColor.rgb * brightness, 1.);
}
`;
    const planeWidth = textCanvas.width / 5;
    const planeHeight = textCanvas.height / 5;
    const uniforms = {
      uTextAlpha: { value: textTexture },
      uBackground: { value: bgTexture },
      uTime: { value: 0 },
      uResolution: {
        value: new THREE.Vector2(window.innerWidth, window.innerHeight),
      },
      clickUvs: { value: [...Array(8)].map(() => new THREE.Vector2(-10, -10)) },
      clickTimes: { value: new Float32Array(8).fill(-1) },
      clickRadius: { value: 0.2 },
      waveFrequency: { value: 60.0 },
      waveSpeed: { value: 15 },
      waveAmplitude: { value: 0.7 },
      fadeSpeed: { value: 0.25 },
      ringSpeed: { value: 0.025 },
      strengthScale: { value: 0.1 },
      strengthMax: { value: 0.3 },
      brightnessMin: { value: 0.8 },
      brightnessMax: { value: 1.2 },
      aspectRatio: { value: planeWidth / planeHeight },
      waterturbulence: {
        value: new THREE.TextureLoader().load(
          "https://cdn.jsdelivr.net/gh/Timelordregeneration10/kilala-img-bed/waterturbulence.png",
        ),
      },
    };
    uniforms.waterturbulence.value.wrapS = THREE.RepeatWrapping;
    uniforms.waterturbulence.value.wrapT = THREE.RepeatWrapping;

    const material: any = new THREE.ShaderMaterial({
      vertexShader: vertex,
      fragmentShader: fragment,
      uniforms: uniforms,
      transparent: true,
      depthTest: false,
    });

    const geometry = new THREE.PlaneGeometry(planeWidth, planeHeight);
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(0, 0, -160);
    scene.add(mesh);

    const clock = new THREE.Clock();
    const raycaster = new THREE.Raycaster();
    const mouse = new THREE.Vector2();
    const MAX_CLICKS = 8;
    const clickQueue: any[] = [];
    const MIN_MOVE_DISTANCE = window.innerWidth / 10;
    let lastTriggerPos = { x: -1e9, y: -1e9 };

    function triggerRippleAtMouse(clientX: number, clientY: number) {
      const rect = renderer.domElement.getBoundingClientRect();
      mouse.x = ((clientX - rect.left) / rect.width) * 2 - 1;
      mouse.y = -((clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(mouse, camera);
      const hits: any[] = raycaster.intersectObject(mesh);
      if (hits.length > 0) {
        const uv = hits[0].uv.clone();
        const t = clock.getElapsedTime();
        clickQueue.push({ uv, time: t });
        if (clickQueue.length > MAX_CLICKS) clickQueue.shift();
        syncClicksToUniforms();
        return true;
      }
      return false;
    }

    function syncClicksToUniforms() {
      const uvs = material.uniforms.clickUvs.value;
      const times = material.uniforms.clickTimes.value;
      for (let i = 0; i < MAX_CLICKS; i++) {
        if (i < clickQueue.length) {
          uvs[i].copy(clickQueue[i].uv);
          times[i] = clickQueue[i].time;
        } else {
          uvs[i].set(-10, -10);
          times[i] = -1;
        }
      }
    }

    renderer.domElement.addEventListener("click", (e) => {
      triggerRippleAtMouse(e.clientX, e.clientY);
    });

    renderer.domElement.addEventListener("mousemove", (e) => {
      const dx = e.clientX - lastTriggerPos.x;
      const dy = e.clientY - lastTriggerPos.y;
      const dist = Math.sqrt(dx * dx + dy * dy);
      if (dist >= MIN_MOVE_DISTANCE) {
        triggerRippleAtMouse(e.clientX, e.clientY);
        lastTriggerPos.x = e.clientX;
        lastTriggerPos.y = e.clientY;
      }
    });

    function animate() {
      requestAnimationFrame(animate);
      uniforms.uTime.value = clock.getElapsedTime();
      // @ts-ignore
      material_g.uniforms.uTime.value = clock.getElapsedTime();
      composer.render();

      mesh_g.rotation.y = mesh_g.rotation.y + 0.0002;
    }
    animate();

    function resize() {
      if (!threeCubeRef.current) return;
      w = threeCubeRef.current.clientWidth;
      h = threeCubeRef.current.clientHeight;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      uniforms.uResolution.value.set(w, h);
      uniforms.aspectRatio.value = planeWidth / planeHeight;
    }

    window.addEventListener("resize", resize);

    const warning = threeCubeRef.current;
    return () => {
      if (warning) {
        warning.removeChild(renderer.domElement);
      }
      renderer.dispose();
    };
  }, []);

  return (
    <div className="h-full w-full relative">
      <div
        className=" absolute top-0 left-0 w-full h-full"
        ref={threeCubeRef}
      ></div>
    </div>
  );
}
