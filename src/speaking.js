const REST_POSE = {
  height: 1, width: 1, depth: 1, taper: 0, forward: 0, bend: 0,
  curve: 0, ripple: 0, phase: 0, pitch: 0, lift: 0,
};

export function speakingPose(style, time, envelope, intensity) {
  const level = envelope * intensity;
  if (!level) return REST_POSE;
  // Only stronger syllables produce a visible bounce.
  const accent = Math.max(0, envelope - 0.3) * intensity;
  switch (style) {
    case 'natural':
      return {
        ...REST_POSE,
        pitch: 0.14 * level,
        lift: 0.035 * accent,
        height: 1 + 0.018 * level,
        bend: Math.sin(time * 2.1) * 0.045 * level,
      };
    case 'energetic':
      return {
        ...REST_POSE,
        lift: 0.075 * level + 0.06 * accent,
        pitch: 0.1 * level,
        bend: Math.sin(time * 4.5) * 0.15 * level,
        height: 1 + 0.065 * level,
        width: 1 - 0.04 * level,
      };
    case 'subtle':
      return {
        ...REST_POSE,
        pitch: 0.045 * level,
        height: 1 + 0.03 * level,
        width: 1 - 0.012 * level,
      };
    case 'elastic':
      return {
        ...REST_POSE,
        height: 1 + level * 0.19,
        width: 1 - level * 0.095,
        depth: 1 + level * 0.04,
        taper: level * 0.14,
        forward: level * 0.08,
        bend: Math.sin(time * 2.5) * level * 0.05,
        ripple: level * 0.045,
        phase: -time * 5,
      };
    default:
      return REST_POSE;
  }
}

const DEFORMATION_GLSL = /* glsl */`
uniform vec4 warpShape, warpBend;
uniform vec3 warpRange;
uniform vec2 speechGesture;
uniform float followYaw;
uniform vec2 eyeOffset;
// Orbit 0.11 uses a shared dark, semi-gloss material for the fitted eyes.
// Offset them in the character's local plane before the body turns.
vec3 followEyes(vec3 point) {
  if (abs(d.colorRoughness.w - 0.55) < 0.001 &&
      all(lessThan(d.colorRoughness.rgb, vec3(0.012))) && d.referencePose.w == 0.0) {
    point.xy += eyeOffset;
  }
  return point;
}
mat2 turnToFace() {
  float c = cos(followYaw), s = sin(followYaw);
  return mat2(c, -s, s, c);
}
mat2 speechPitch() {
  float c = cos(speechGesture.x), s = sin(speechGesture.x);
  return mat2(c, s, -s, c);
}
vec3 warpPosition(vec3 p) {
  if (followYaw == 0.0 && speechGesture.x == 0.0 && speechGesture.y == 0.0 && all(equal(warpShape, vec4(1.0, 1.0, 1.0, 0.0))) && all(equal(warpBend, vec4(0.0)))) return p;
  float u = clamp((p.y - warpRange.x) / warpRange.y, 0.0, 1.0);
  float contour = 1.0 + warpShape.w * (u - 0.5)
    + warpBend.w * sin(3.14159265 * u) * sin(12.56637061 * u + warpRange.z);
  vec3 result = vec3(p.x * warpShape.x * contour + warpBend.x * u * u + warpBend.z * sin(3.14159265 * u),
    warpRange.x + (p.y - warpRange.x) * warpShape.y,
    p.z * warpShape.z + warpBend.y * u * u);
  float pivot = warpRange.x + warpRange.y * 0.5;
  result.yz = speechPitch() * (result.yz - vec2(pivot, 0.0));
  result.y += pivot + speechGesture.y * warpRange.y;
  result.xz = turnToFace() * result.xz;
  return result;
}
vec3 warpNormal(vec3 n, vec3 p) {
  if (followYaw == 0.0 && speechGesture.x == 0.0 && speechGesture.y == 0.0 && all(equal(warpShape, vec4(1.0, 1.0, 1.0, 0.0))) && all(equal(warpBend, vec4(0.0)))) return normalize(n);
  float rawU = (p.y - warpRange.x) / warpRange.y;
  float u = clamp(rawU, 0.0, 1.0);
  float q = sin(3.14159265 * u), c = cos(3.14159265 * u);
  float s = sin(12.56637061 * u + warpRange.z), w = cos(12.56637061 * u + warpRange.z);
  float contour = 1.0 + warpShape.w * (u - 0.5) + warpBend.w * q * s;
  float derivative = warpShape.w + warpBend.w * (3.14159265 * c * s + 12.56637061 * q * w);
  float dx = (p.x * warpShape.x * derivative + 2.0 * warpBend.x * u + warpBend.z * 3.14159265 * c) / warpRange.y;
  float dz = 2.0 * warpBend.y * u / warpRange.y;
  if (rawU < 0.0 || rawU > 1.0) { dx = 0.0; dz = 0.0; }
  vec3 result = vec3(n.x / (warpShape.x * contour), 0.0, n.z / warpShape.z);
  result.y = (n.y - dx * result.x - dz * result.z) / warpShape.y;
  result.yz = speechPitch() * result.yz;
  result.xz = turnToFace() * result.xz;
  return normalize(result);
}`;

// Orbit 0.11 gives the two reaction hands a smooth material. Sample the
// current body's pile in hand-local coordinates so it moves with each hand.
function extendCoat(source) {
  const material = 'vec4 felipeMaterial(int material) {';
  return source.replace(material, 'uniform highp vec4 coatSettings;\nuniform vec4 bodyCoat;\n' + material)
    .replace('vec3 p=furSurface.xyz/(d.fur.x/.018)',
      'vec3 p=furSurface.xyz * (d.fur.x > 0. ? 1. : .26) / (max(d.fur.x,bodyCoat.w)/.018)')
    .replace('albedo*=mix(.48,1.28,value)*.916;',
      'albedo*=max(.08,mix(.86,mix(.35,1.38,value)*.916,coatSettings.w));')
    .replace('alpha*= (1.-pow', 'alpha*=min(1.,coatSettings.y); alpha*= (1.-pow')
    .replace('albedo*=mix(.78,1.15,fibers.r)', 'albedo*=mix(1.,mix(.78,1.15,fibers.r),coatSettings.w)')
    .replace('n=normalize(n+relief*.7);','n=normalize(n+relief*.95*coatSettings.w);')
    .replace('void main() {', `void main() {
    if (bodyCoat.w > 0. && d.referencePose.w == 0. && abs(d.colorRoughness.w-.78) < .001) {
      outputColor=felipeMaterial(1);
      return;
    }`)
    .replace('vec3 albedo=d.colorRoughness.xyz,emission',
      'vec3 albedo=material==1 && d.fur.x==0. ? bodyCoat.rgb : d.colorRoughness.xyz,emission');
}

function extendVoiceShader(source) {
  if (source.includes('vec4 felipeMaterial(int material)')) return extendCoat(source);
  const fur = 'worldPosition=world;worldNormal=transformedNormal;';
  const body = 'worldPosition = world.xyz;';
  if (!source.includes('vec3 signaturePosition(') || !source.includes(fur) || !source.includes(body)) return source;
  // Independently scale strand height, instance coverage and ribbon width.
  // The silhouette uses screen-facing ribbons with a separate width term.
  return source.replace('void felipeFurVertex() {', 'uniform highp vec4 coatSettings;\nvoid felipeFurVertex() {')
    .replace('float len=d.fur.x*seed.y', 'float len=coatSettings.x*d.fur.x*seed.y')
    .replace('width*=sqrt(groomScale);', 'width*=sqrt(groomScale)*coatSettings.z;')
    .replace('screenSide*d.fur.y', 'screenSide*coatSettings.z*d.fur.y')
    .replace('float fade=clamp((budget-', 'float fade=clamp((budget*coatSettings.y-')
    .replace('if(fade<=0.)', 'if(fade<=0. || coatSettings.x<=0. || coatSettings.z<=0.)')
    .replace('vec3 signaturePosition(', DEFORMATION_GLSL + '\nvec3 signaturePosition(')
    .replace('d.world*vec4(p,1.0)', 'd.world*vec4(followEyes(p),1.0)')
    .replace(fur, 'transformedNormal=warpNormal(transformedNormal,world); world=warpPosition(world);\n    ' + fur)
    .replace(body, 'n=warpNormal(n,world.xyz); world.xyz=warpPosition(world.xyz);\n    ' + body);
}

// The copied SDK owns geometry, fitting, materials and animation. This adapter
// extends its vertex shader before compilation, on this canvas only. Positions,
// normals and shadow vertices share one field; no vertex readback/rebuilds.
// The shader hooks and uniform layout match Orbit 0.11.
export function attachVoiceMotion(canvas, coatSettings) {
  const originalGetContext = canvas.getContext;
  const shape = new Float32Array([1, 1, 1, 0]), bend = new Float32Array(4), range = new Float32Array([-1, 2, 0]);
  let gl, currentProgram, restore, span = 2, pose = REST_POSE;
  const bodyCoat = new Float32Array(4);
  const gesture = new Float32Array(2);
  const locations = new WeakMap();
  function upload(program) {
    if (!gl || !program) return;
    let uniforms = locations.get(program);
    if (!uniforms) {
      uniforms = ['warpShape', 'warpBend', 'warpRange', 'speechGesture', 'followYaw', 'eyeOffset', 'bodyCoat', 'coatSettings'].map(name => gl.getUniformLocation(program, name));
      locations.set(program, uniforms);
    }
    if (uniforms[7]) gl.uniform4fv(uniforms[7], coatSettings);
    if (uniforms[6]) gl.uniform4fv(uniforms[6], bodyCoat);
    if (uniforms[0] === null) return;
    gl.uniform4fv(uniforms[0], shape); gl.uniform4fv(uniforms[1], bend); gl.uniform3fv(uniforms[2], range);
    gl.uniform2fv(uniforms[3], gesture);
    gl.uniform1f(uniforms[4], pose.yaw ?? 0);
    gl.uniform2f(uniforms[5], (pose.eyeX ?? 0) * 0.11, -(pose.eyeY ?? 0) * 0.075);
  }
  function update(nextPose) {
    pose = nextPose;
    shape.set([pose.width, pose.height, pose.depth, pose.taper]);
    bend.set([pose.bend * span / 2, pose.forward * span / 2, pose.curve * span / 2, pose.ripple]);
    range[2] = pose.phase;
    gesture.set([pose.pitch, pose.lift]);
    upload(currentProgram);
  }
  canvas.getContext = function (...args) {
    const context = originalGetContext.apply(canvas, args);
    if (!context || args[0] !== 'webgl2' || gl) return context;
    gl = context;
    const shaderSource = gl.shaderSource, useProgram = gl.useProgram, bufferData = gl.bufferData;
    gl.shaderSource = function (shader, source) {
      const extended = extendVoiceShader(source);
      return shaderSource.call(gl, shader, extended);
    };
    gl.useProgram = function (program) { useProgram.call(gl, program); currentProgram = program; upload(program); };
    gl.bufferData = function (...values) {
      const [target, source, , start = 0, count = source?.length] = values;
      // First packed DrawBlock entry is the body. Paint bounds describe its
      // neutral surface. Convert to world coordinates for every fitted part.
      if (target === gl.UNIFORM_BUFFER && source instanceof Uint8Array && count >= 368 && count !== 464 && start % 4 === 0) {
        const data = new Float32Array(source.buffer, source.byteOffset + start, 92);
        const height = 1 / data[67], width = 1 / data[66];
        const size = height * Math.abs(data[5]);
        if (height > 0.3 && height < 5 && width > 0.3 && width < 5 && size > 0.3 && size < 6 && data[15] === 1) {
          bodyCoat.set([data[32], data[33], data[34], data[76]]);
          span = size; range[0] = (data[65] - height / 2) * data[5] + data[13]; range[1] = span;
          update(pose);
        }
      }
      return bufferData.apply(gl, values);
    };
    restore = () => { gl.shaderSource = shaderSource; gl.useProgram = useProgram; gl.bufferData = bufferData; };
    return gl;
  };
  return { update,
    dispose() { restore?.(); canvas.getContext = originalGetContext; gl = undefined; currentProgram = undefined; } };
}
