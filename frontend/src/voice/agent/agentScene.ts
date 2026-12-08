import * as THREE from 'three'
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js'
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js'

import { ambientLayout, orbScale, rippleReach, WORLD_HEIGHT } from './sceneLayout'

export type RGB = [number, number, number]

export type ScenePalette = { primary: RGB; c2: RGB; c3: RGB; bg: RGB }

/** What the page hands the scene on every frame. */
export type SceneInput = {
  /** Overall voice loudness, 0..1. */
  level: number
  /** Voice energy in the low, mid and high bands, 0..1. */
  low: number
  mid: number
  high: number
  /** A tap on the orb, 1 when it happens, fading on its own. */
  pulse: number
  /** How close the pointer is to the orb, 0..1, and its direction from the orb's centre. */
  hover: number
  hoverX: number
  hoverY: number
  /** The pointer across the screen, -1..1. */
  tiltX: number
  tiltY: number
  /** Where the orb sits on the canvas, in CSS pixels. */
  anchorX: number
  anchorY: number
  anchorSize: number
  calm: boolean
  /** Focused-deck tint for the ambient layer, or null for the plain scene. */
  accent: RGB | null
}

export type VoiceScene = {
  dispose: () => void
}

const NOISE = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0);
  const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy));
  vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);
  vec3 l=1.0-g;
  vec3 i1=min(g.xyz,l.zxy);
  vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;
  vec3 x2=x0-i2+C.yyy;
  vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857;
  vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z);
  vec4 x_=floor(j*ns.z);
  vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy;
  vec4 y=y_*ns.x+ns.yyyy;
  vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);
  vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0;
  vec4 s1=floor(b1)*2.0+1.0;
  vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;
  vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);
  vec3 p1=vec3(a0.zw,h.y);
  vec3 p2=vec3(a1.xy,h.z);
  vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);
  m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}
`

const ORB_VERTEX = /* glsl */ `
uniform float uTime;
uniform float uLevel;
uniform float uLow;
uniform float uMid;
uniform float uHigh;
uniform float uHover;
uniform float uPulse;
uniform vec3 uHoverDir;
varying vec3 vNormal;
varying vec3 vView;
varying float vNoise;
varying float vHeight;
${NOISE}
float field(vec3 n){
  float a=snoise(n*1.3+vec3(uTime*0.32));
  float b=snoise(n*3.1-vec3(0.0,uTime*0.7,uTime*0.3));
  float d=a*(0.07+uLow*0.32)+b*(0.025+uMid*0.16+uHigh*0.06);
  d+=uPulse*0.07;
  d+=uHover*0.16*pow(max(dot(n,uHoverDir),0.0),4.0);
  return d;
}
vec3 shape(vec3 n){
  return n*(1.0+field(n));
}
void main(){
  vec3 n=normalize(position);
  vec3 p=shape(n);
  vec3 t=normalize(cross(n,abs(n.y)>0.9?vec3(1.0,0.0,0.0):vec3(0.0,1.0,0.0)));
  vec3 b=cross(n,t);
  float e=0.012;
  vec3 pa=shape(normalize(n+t*e));
  vec3 pb=shape(normalize(n+b*e));
  vec3 nn=normalize(cross(pa-p,pb-p));
  if(dot(nn,n)<0.0) nn=-nn;
  vNoise=snoise(n*2.0+vec3(uTime*0.2));
  vHeight=field(n);
  vec4 mv=modelViewMatrix*vec4(p,1.0);
  vNormal=normalize(normalMatrix*nn);
  vView=-mv.xyz;
  gl_Position=projectionMatrix*mv;
}
`

const ORB_FRAGMENT = /* glsl */ `
uniform vec3 uA;
uniform vec3 uB;
uniform vec3 uC;
uniform float uLevel;
varying vec3 vNormal;
varying vec3 vView;
varying float vNoise;
varying float vHeight;
void main(){
  vec3 n=normalize(vNormal);
  vec3 v=normalize(vView);
  float fres=pow(1.0-max(dot(n,v),0.0),2.2);
  float k=smoothstep(-0.7,0.9,vNoise+vHeight*3.0);
  vec3 base=mix(uA*0.25,uB*0.8,k);
  base=mix(base,uC,smoothstep(0.45,1.0,vNoise)*0.6);
  vec3 L=normalize(vec3(-0.45,0.75,0.6));
  float diff=max(dot(n,L),0.0);
  vec3 H=normalize(L+v);
  float spec=pow(max(dot(n,H),0.0),60.0);
  vec3 col=base*(0.12+0.6*diff);
  col+=vec3(spec)*0.55;
  col+=uB*fres*(0.55+uLevel*1.4);
  col+=uC*pow(fres,5.0)*0.5;
  col+=uB*smoothstep(0.08,0.3,vHeight)*(0.15+uLevel*0.8);
  gl_FragColor=vec4(col,1.0);
}
`

const PARTICLE_VERTEX = /* glsl */ `
uniform float uTime;
uniform float uLevel;
uniform float uHigh;
uniform float uPixel;
attribute float aSeed;
attribute float aSize;
varying float vTone;
varying float vAlpha;
void main(){
  float s=aSeed*6.2831;
  vec3 p=position;
  float r=length(p);
  vec3 dir=p/max(r,0.0001);
  float push=uLevel*0.5*(0.45+0.55*sin(s*3.0+uTime*4.0))+uHigh*0.25;
  p+=dir*push*r*0.3;
  p+=vec3(sin(uTime*0.6+s),cos(uTime*0.5+s*1.3),sin(uTime*0.4+s*2.1))*0.05*(1.0+uLevel*3.0);
  vec4 mv=modelViewMatrix*vec4(p,1.0);
  gl_PointSize=aSize*uPixel*(1.0+uLevel*0.9)*(10.0/-mv.z);
  gl_Position=projectionMatrix*mv;
  vTone=fract(aSeed*7.31);
  vAlpha=(0.25+0.75*fract(aSeed*13.7))*(0.65+0.35*sin(uTime*2.0+s*5.0));
}
`

const PARTICLE_FRAGMENT = /* glsl */ `
uniform vec3 uA;
uniform vec3 uB;
uniform vec3 uC;
uniform float uOpacity;
varying float vTone;
varying float vAlpha;
void main(){
  float d=length(gl_PointCoord-0.5);
  if(d>0.5) discard;
  float a=pow(1.0-d*2.0,1.6)*vAlpha*uOpacity;
  vec3 col=vTone<0.6?uB:(vTone<0.85?uA*1.6:uC);
  gl_FragColor=vec4(col,a);
}
`

const BACKDROP_FRAGMENT = /* glsl */ `
uniform vec2 uRes;
uniform vec2 uCenter;
uniform float uRadius;
uniform vec2 uOrbCenter;
uniform float uOrbRadius;
uniform float uLevel;
uniform float uTime;
uniform vec3 uA;
uniform vec3 uB;
uniform vec3 uC;
uniform vec3 uBg;
uniform vec3 uAccent;
uniform float uAccentMix;
${NOISE}
void main(){
  vec2 p=gl_FragCoord.xy;
  vec2 uv=p/uRes;
  // Ambient glow: centre and radius come from the viewport, never from
  // the orb anchor, so opening a deck cannot shrink the environment.
  float d=distance(p,uCenter)/uRadius;
  float glow=exp(-d*d*0.55)*(0.13+uLevel*0.55);
  float halo=exp(-d*0.7)*0.12;
  // The orb keeps its own small halo that travels and shrinks with it.
  float od=distance(p,uOrbCenter)/max(uOrbRadius,1.0);
  float orbHalo=exp(-od*od*0.55)*(0.16+uLevel*0.55);
  float n=snoise(vec3(uv*vec2(uRes.x/uRes.y,1.0)*1.4,uTime*0.06));
  float m=snoise(vec3(uv*3.0,uTime*0.09+4.0));
  float band=smoothstep(0.15,0.95,n)*(0.07+uLevel*0.18);
  vec3 col=uBg;
  col=mix(col,uA,glow*0.42);
  col+=uC*halo*0.18;
  col+=mix(uB,uAccent,uAccentMix)*orbHalo*0.35;
  col+=mix(uA,uB,uv.x)*band;
  col+=uB*smoothstep(0.6,1.0,m)*0.025;
  // Focused-deck tint washes the whole environment, gently.
  col+=uAccent*uAccentMix*(glow*0.3+band*0.5);
  // Edge rim light (the Apple Intelligence grammar, in our palette):
  // brightest at the screen edges, breathing with the voice.
  float edge=min(min(uv.x,1.0-uv.x)*uRes.x,min(uv.y,1.0-uv.y)*uRes.y);
  float rim=exp(-edge/(0.055*min(uRes.x,uRes.y)));
  float breathe=0.55+0.45*sin(uTime*1.4+uv.x*3.0+uv.y*2.0);
  col+=mix(uB,uAccent,uAccentMix)*rim*(0.05+uLevel*0.16)*breathe;
  float vig=smoothstep(1.25,0.25,length(uv-0.5)*1.35);
  col*=mix(0.45,1.0,vig);
  gl_FragColor=vec4(col,1.0);
}
`

const STAR_VERTEX = /* glsl */ `
uniform float uTime;
uniform float uLevel;
uniform float uPixel;
uniform vec2 uHalf;
attribute float aSeed;
attribute float aSize;
varying float vTone;
varying float vAlpha;
void main(){
  // Stars live in normalised viewport space (x,y in -1..1 across the
  // whole screen) and drift slowly, wrapping at the edges. Nothing here
  // knows where the orb is: the field covers the screen in both states.
  vec3 p=position;
  float drift=fract(aSeed*3.7+uTime*0.004*(0.4+fract(aSeed*9.1)));
  p.x=mod(p.x+drift*2.0+1.0,2.0)-1.0;
  p.y+=sin(uTime*0.25+aSeed*40.0)*0.012;
  // Voice energy pushes stars a little outward from screen centre.
  p.xy*=1.0+uLevel*0.05;
  vec3 world=vec3(p.x*uHalf.x,p.y*uHalf.y,p.z);
  vec4 mv=modelViewMatrix*vec4(world,1.0);
  gl_PointSize=aSize*uPixel*(1.0+uLevel*1.1)*(10.0/-mv.z);
  gl_Position=projectionMatrix*mv;
  vTone=fract(aSeed*7.31);
  float twinkle=0.55+0.45*sin(uTime*(1.2+fract(aSeed*5.3)*2.4)+aSeed*80.0);
  vAlpha=(0.3+0.7*fract(aSeed*13.7))*twinkle*(0.75+uLevel*0.6);
}
`

const STAR_FRAGMENT = /* glsl */ `
uniform vec3 uA;
uniform vec3 uB;
uniform vec3 uC;
uniform vec3 uAccent;
uniform float uAccentMix;
varying float vTone;
varying float vAlpha;
void main(){
  float d=length(gl_PointCoord-0.5);
  if(d>0.5) discard;
  float a=pow(1.0-d*2.0,1.6)*vAlpha;
  vec3 col=vTone<0.6?uB:(vTone<0.85?uA*1.6:uC);
  col=mix(col,uAccent,uAccentMix*0.45);
  gl_FragColor=vec4(col,a);
}
`

function toColor(c: RGB): THREE.Color {
  return new THREE.Color().setRGB(
    c[0] / 255,
    c[1] / 255,
    c[2] / 255,
    THREE.SRGBColorSpace,
  )
}

function rand(seed: number): () => number {
  let s = seed
  return () => {
    s = (s * 16807) % 2147483647
    return (s - 1) / 2147483646
  }
}

/**
 * The 3D voice orb: a glossy sphere that deforms with the voice, a wireframe shell,
 * orbits with moons and a close particle shell (the orb unit, anchored to the page's
 * orb box), over an ambient layer — backdrop glow/nebula, edge rim, full-viewport
 * star field and swirling disc — that is sized from the viewport alone and never
 * shrinks with the orb. All lit with bloom.
 * Throws when the browser has no WebGL.
 */
export function createVoiceScene(
  canvas: HTMLCanvasElement,
  palette: ScenePalette,
  read: (dt: number) => SceneInput,
): VoiceScene {
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    powerPreference: 'high-performance',
  })
  const small = canvas.clientWidth < 640
  renderer.setPixelRatio(
    Math.min(window.devicePixelRatio || 1, small ? 1.5 : 1.75),
  )

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100)
  camera.position.set(0, 0, 10)

  const A = toColor(palette.primary)
  const B = toColor(palette.c2)
  const C = toColor(palette.c3)
  const BG = toColor(palette.bg)
  scene.background = BG

  // Backdrop: a full-screen glow that follows the orb and the voice
  const backdropMat = new THREE.ShaderMaterial({
    uniforms: {
      uRes: { value: new THREE.Vector2(1, 1) },
      uCenter: { value: new THREE.Vector2(0, 0) },
      uRadius: { value: 100 },
      uOrbCenter: { value: new THREE.Vector2(0, 0) },
      uOrbRadius: { value: 100 },
      uLevel: { value: 0 },
      uTime: { value: 0 },
      uA: { value: A },
      uB: { value: B },
      uC: { value: C },
      uBg: { value: BG },
      uAccent: { value: B.clone() },
      uAccentMix: { value: 0 },
    },
    vertexShader: 'void main(){gl_Position=vec4(position.xy,0.0,1.0);}',
    fragmentShader: BACKDROP_FRAGMENT,
    depthTest: false,
    depthWrite: false,
  })
  const backdrop = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), backdropMat)
  backdrop.frustumCulled = false
  backdrop.renderOrder = -10
  scene.add(backdrop)

  // AMBIENT layer: viewport-sized, anchor-free. Stars and the swirling
  // disc live here so the environment stays full-screen and alive when
  // the orb shrinks for the visual decks.
  const ambient = new THREE.Group()
  scene.add(ambient)

  // Everything that belongs to the orb sits in the anchor, placed over the page's orb button
  const anchor = new THREE.Group()
  scene.add(anchor)
  const tilt = new THREE.Group()
  anchor.add(tilt)

  const orbMat = new THREE.ShaderMaterial({
    uniforms: {
      uTime: { value: 0 },
      uLevel: { value: 0 },
      uLow: { value: 0 },
      uMid: { value: 0 },
      uHigh: { value: 0 },
      uHover: { value: 0 },
      uPulse: { value: 0 },
      uHoverDir: { value: new THREE.Vector3(0, 0, 1) },
      uA: { value: A },
      uB: { value: B },
      uC: { value: C },
    },
    vertexShader: ORB_VERTEX,
    fragmentShader: ORB_FRAGMENT,
  })
  const orb = new THREE.Mesh(
    new THREE.IcosahedronGeometry(1, small ? 24 : 36),
    orbMat,
  )
  tilt.add(orb)

  // Wireframe shell with glowing vertices
  const shell = new THREE.Group()
  const shellGeo = new THREE.IcosahedronGeometry(1.34, 2)
  const shellLineMat = new THREE.LineBasicMaterial({
    color: B,
    transparent: true,
    opacity: 0.22,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  shell.add(
    new THREE.LineSegments(new THREE.EdgesGeometry(shellGeo), shellLineMat),
  )
  const shellDotMat = new THREE.PointsMaterial({
    color: C,
    size: 0.05,
    transparent: true,
    opacity: 0.8,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  shell.add(new THREE.Points(shellGeo, shellDotMat))
  tilt.add(shell)

  // Orbits, each with a moon
  const orbitMat = new THREE.LineBasicMaterial({
    color: B,
    transparent: true,
    opacity: 0.3,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  const moonMats = [
    new THREE.MeshBasicMaterial({ color: C }),
    new THREE.MeshBasicMaterial({ color: B }),
    new THREE.MeshBasicMaterial({ color: C }),
  ]
  const moonGeo = new THREE.SphereGeometry(1, 20, 20)
  const orbitDefs = [
    { r: 1.85, rot: [1.15, 0.25, 0], speed: 0.45, size: 0.06 },
    { r: 2.3, rot: [1.5, -0.55, 0.35], speed: -0.3, size: 0.045 },
    { r: 2.85, rot: [0.85, 0.7, -0.2], speed: 0.2, size: 0.07 },
  ]
  const orbits = orbitDefs.map((def, i) => {
    const pivot = new THREE.Group()
    pivot.rotation.set(def.rot[0] ?? 0, def.rot[1] ?? 0, def.rot[2] ?? 0)
    const pts: Array<THREE.Vector3> = []
    for (let k = 0; k < 180; k++) {
      const a = (k / 180) * Math.PI * 2
      pts.push(new THREE.Vector3(Math.cos(a) * def.r, Math.sin(a) * def.r, 0))
    }
    pivot.add(
      new THREE.LineLoop(
        new THREE.BufferGeometry().setFromPoints(pts),
        orbitMat,
      ),
    )
    const moon = new THREE.Mesh(
      moonGeo,
      moonMats[i] ?? new THREE.MeshBasicMaterial({ color: C }),
    )
    moon.scale.setScalar(def.size)
    pivot.add(moon)
    tilt.add(pivot)
    return { def, pivot, moon, angle: i * 2.1 }
  })

  // Particle cloud: a dense shell around the orb and a tilted disc that swirls
  const particleMat = new THREE.ShaderMaterial({
    uniforms: {
      uTime: { value: 0 },
      uLevel: { value: 0 },
      uHigh: { value: 0 },
      uPixel: { value: renderer.getPixelRatio() },
      uOpacity: { value: 1 },
      uA: { value: A },
      uB: { value: B },
      uC: { value: C },
    },
    vertexShader: PARTICLE_VERTEX,
    fragmentShader: PARTICLE_FRAGMENT,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  const random = rand(7)
  const makeCloud = (count: number, place: (i: number) => THREE.Vector3) => {
    const pos = new Float32Array(count * 3)
    const seed = new Float32Array(count)
    const size = new Float32Array(count)
    for (let i = 0; i < count; i++) {
      const v = place(i)
      pos[i * 3] = v.x
      pos[i * 3 + 1] = v.y
      pos[i * 3 + 2] = v.z
      seed[i] = random()
      size[i] = 1.2 + random() * 2.6
    }
    const geo = new THREE.BufferGeometry()
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3))
    geo.setAttribute('aSeed', new THREE.BufferAttribute(seed, 1))
    geo.setAttribute('aSize', new THREE.BufferAttribute(size, 1))
    const points = new THREE.Points(geo, particleMat)
    points.frustumCulled = false
    return points
  }
  const unit = () => {
    const u = random() * 2 - 1
    const a = random() * Math.PI * 2
    const s = Math.sqrt(1 - u * u)
    return new THREE.Vector3(Math.cos(a) * s, u, Math.sin(a) * s)
  }
  const shellCloud = makeCloud(small ? 900 : 1600, () =>
    unit().multiplyScalar(1.15 + Math.pow(random(), 2) * 0.95),
  )
  const disc = new THREE.Group()
  disc.rotation.set(0.38, 0, -0.28)
  const discCloud = makeCloud(small ? 900 : 1700, () => {
    const a = random() * Math.PI * 2
    const r = 1.9 + Math.pow(random(), 0.75) * 4.6
    const y = (random() - 0.5) * 0.4 * (r / 3)
    return new THREE.Vector3(Math.cos(a) * r, y, Math.sin(a) * r)
  })
  disc.add(discCloud)
  tilt.add(shellCloud)
  ambient.add(disc)

  // Full-viewport star field: normalised positions, drift + twinkle in
  // the shader, voice-reactive size/alpha. Independent of the anchor.
  const starMat = new THREE.ShaderMaterial({
    uniforms: {
      uTime: { value: 0 },
      uLevel: { value: 0 },
      uPixel: { value: renderer.getPixelRatio() },
      uHalf: { value: new THREE.Vector2(5, 3) },
      uA: { value: A },
      uB: { value: B },
      uC: { value: C },
      uAccent: { value: B.clone() },
      uAccentMix: { value: 0 },
    },
    vertexShader: STAR_VERTEX,
    fragmentShader: STAR_FRAGMENT,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  const starCount = small ? 700 : 1200
  const starPos = new Float32Array(starCount * 3)
  const starSeed = new Float32Array(starCount)
  const starSize = new Float32Array(starCount)
  for (let i = 0; i < starCount; i++) {
    starPos[i * 3] = random() * 2 - 1
    starPos[i * 3 + 1] = random() * 2 - 1
    starPos[i * 3 + 2] = -3.5 + random() * 4
    starSeed[i] = random()
    starSize[i] = 0.8 + random() * 2.0
  }
  const starGeo = new THREE.BufferGeometry()
  starGeo.setAttribute('position', new THREE.BufferAttribute(starPos, 3))
  starGeo.setAttribute('aSeed', new THREE.BufferAttribute(starSeed, 1))
  starGeo.setAttribute('aSize', new THREE.BufferAttribute(starSize, 1))
  const stars = new THREE.Points(starGeo, starMat)
  stars.frustumCulled = false
  ambient.add(stars)

  // Ripples that leave the orb on voice peaks and taps
  const rippleGeo = new THREE.RingGeometry(1, 1.02, 128)
  const ripples = Array.from({ length: 5 }, () => {
    const mat = new THREE.MeshBasicMaterial({
      color: B,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    })
    const mesh = new THREE.Mesh(rippleGeo, mat)
    mesh.visible = false
    anchor.add(mesh)
    return { mesh, mat, life: 0 }
  })
  let lastRipple = 0

  // Bloom
  const composer = new EffectComposer(renderer)
  composer.addPass(new RenderPass(scene, camera))
  const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.5, 0.5, 0.3)
  composer.addPass(bloom)
  composer.addPass(new OutputPass())

  let w = 0
  let h = 0
  const fit = () => {
    const cw = canvas.clientWidth
    const ch = canvas.clientHeight
    if (cw === w && ch === h) return
    w = cw
    h = ch
    renderer.setSize(w, h, false)
    composer.setPixelRatio(renderer.getPixelRatio())
    composer.setSize(w, h)
    camera.aspect = w / Math.max(1, h)
    camera.updateProjectionMatrix()
  }

  const worldHeight = WORLD_HEIGHT
  let t = 0
  let last = performance.now()
  let raf = 0
  let rotX = 0
  let rotY = 0
  const accentColor = B.clone()
  let accentMix = 0

  const frame = (now: number) => {
    const dt = Math.min(0.05, (now - last) / 1000)
    last = now
    fit()
    const s = read(dt)
    const speed = s.calm ? 0.15 : 1
    t += dt * speed
    const dpr = renderer.getPixelRatio()

    // Place the orb over the page's orb button
    const perPx = worldHeight / Math.max(1, h)
    anchor.position.set(
      (s.anchorX - w / 2) * perPx,
      -(s.anchorY - h / 2) * perPx,
      0,
    )
    const base = orbScale(s.anchorSize, h)
    anchor.scale.setScalar(
      base * (1 + Math.sin(t * 1.3) * 0.015 + s.level * 0.06 + s.pulse * 0.05),
    )

    // Pointer tilts the whole scene a little
    rotX += (s.tiltY * 0.22 - rotX) * 0.05
    rotY += (s.tiltX * 0.32 - rotY) * 0.05
    tilt.rotation.set(-rotX, rotY, 0)

    // Ambient layer: placed from the viewport alone (sceneLayout), with
    // a whisper of pointer parallax so the whole screen feels alive.
    const amb = ambientLayout(w, h)
    disc.position.set(0, amb.discY, 0)
    disc.scale.setScalar(amb.discScale)
    ambient.rotation.set(-rotX * 0.25, rotY * 0.25, 0)

    // Focused-deck tint eases in/out; never snaps.
    const accentTarget = s.accent ? 1 : 0
    accentMix += (accentTarget - accentMix) * Math.min(1, dt * 3)
    if (s.accent) accentColor.lerp(toColor(s.accent), Math.min(1, dt * 4))

    const ou = orbMat.uniforms
    if (ou.uTime) ou.uTime.value = t
    if (ou.uLevel) ou.uLevel.value = s.level
    if (ou.uLow) ou.uLow.value = s.low
    if (ou.uMid) ou.uMid.value = s.mid
    if (ou.uHigh) ou.uHigh.value = s.high
    if (ou.uHover) ou.uHover.value = s.hover
    if (ou.uPulse) ou.uPulse.value = s.pulse
    const hd = ou.uHoverDir?.value
    if (hd instanceof THREE.Vector3) hd.set(s.hoverX, s.hoverY, 0.7).normalize()

    shell.rotation.y += dt * speed * (0.12 + s.level * 0.9)
    shell.rotation.x += dt * speed * 0.05
    shell.scale.setScalar(1 + s.level * 0.22 + s.low * 0.1 + s.pulse * 0.08)
    shellLineMat.opacity = 0.16 + s.level * 0.4
    shellDotMat.opacity = 0.55 + s.level * 0.45

    for (const o of orbits) {
      o.angle += dt * speed * o.def.speed * (1 + s.level * 3)
      o.moon.position.set(
        Math.cos(o.angle) * o.def.r,
        Math.sin(o.angle) * o.def.r,
        0,
      )
      o.pivot.rotation.z += dt * speed * 0.04
    }
    orbitMat.opacity = 0.22 + s.level * 0.35

    const pu = particleMat.uniforms
    if (pu.uTime) pu.uTime.value = t
    if (pu.uLevel) pu.uLevel.value = s.level
    if (pu.uHigh) pu.uHigh.value = s.high
    if (pu.uPixel) pu.uPixel.value = dpr
    shellCloud.rotation.y -= dt * speed * (0.06 + s.level * 0.5)
    discCloud.rotation.y += dt * speed * (0.08 + s.level * 0.7)

    const su = starMat.uniforms
    if (su.uTime) su.uTime.value = t
    if (su.uLevel) su.uLevel.value = s.level
    if (su.uPixel) su.uPixel.value = dpr
    if (su.uAccentMix) su.uAccentMix.value = accentMix
    const starAccent = su.uAccent?.value
    if (starAccent instanceof THREE.Color) starAccent.copy(accentColor)
    const half = su.uHalf?.value
    if (half instanceof THREE.Vector2) half.set(amb.halfW, amb.halfH)

    if (!s.calm && t - lastRipple > 0.35 && (s.level > 0.3 || s.pulse > 0.9)) {
      const free = ripples.find((r) => r.life <= 0)
      if (free) {
        free.life = 1
        free.mesh.visible = true
        lastRipple = t
      }
    }
    for (const r of ripples) {
      if (r.life <= 0) continue
      r.life -= dt * 0.8
      if (r.life <= 0) {
        r.mesh.visible = false
        continue
      }
      r.mesh.scale.setScalar(
        (1.1 + (1 - r.life) * 2.4) * rippleReach(s.anchorSize, h),
      )
      r.mat.opacity = r.life * 0.38
    }

    const bu = backdropMat.uniforms
    if (bu.uTime) bu.uTime.value = t
    if (bu.uLevel) bu.uLevel.value = s.level
    if (bu.uRadius) bu.uRadius.value = amb.glowRadiusPx * dpr
    if (bu.uOrbRadius)
      bu.uOrbRadius.value = Math.max(1, s.anchorSize * 0.55 * dpr)
    if (bu.uAccentMix) bu.uAccentMix.value = accentMix
    const backdropAccent = bu.uAccent?.value
    if (backdropAccent instanceof THREE.Color)
      backdropAccent.copy(accentColor)
    const res = bu.uRes?.value
    if (res instanceof THREE.Vector2) res.set(w * dpr, h * dpr)
    const center = bu.uCenter?.value
    if (center instanceof THREE.Vector2)
      center.set(amb.centerX * dpr, (h - amb.centerY) * dpr)
    const orbCenter = bu.uOrbCenter?.value
    if (orbCenter instanceof THREE.Vector2)
      orbCenter.set(s.anchorX * dpr, (h - s.anchorY) * dpr)

    bloom.strength = 0.45 + s.level * 0.8 + s.pulse * 0.3

    composer.render()
    raf = requestAnimationFrame(frame)
  }
  raf = requestAnimationFrame(frame)

  // Hidden tab: stop rendering entirely (the call audio is unaffected);
  // resume with a fresh clock so nothing jumps.
  const onVisibility = () => {
    if (document.hidden) {
      cancelAnimationFrame(raf)
      raf = 0
    } else if (!raf) {
      last = performance.now()
      raf = requestAnimationFrame(frame)
    }
  }
  document.addEventListener('visibilitychange', onVisibility)

  return {
    dispose: () => {
      document.removeEventListener('visibilitychange', onVisibility)
      cancelAnimationFrame(raf)
      scene.traverse((obj) => {
        if (
          obj instanceof THREE.Mesh ||
          obj instanceof THREE.Points ||
          obj instanceof THREE.Line
        ) {
          obj.geometry.dispose()
          const mat: THREE.Material | Array<THREE.Material> = obj.material
          if (Array.isArray(mat)) mat.forEach((m) => m.dispose())
          else mat.dispose()
        }
      })
      bloom.dispose()
      composer.dispose()
      renderer.dispose()
    },
  }
}
