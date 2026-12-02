"""Carry glTF metallic/roughness channels and bitmap color roles into Max OpenPBR."""
import base64
from collections import Counter
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, unquote_to_bytes


def _uri_data(uri, folder):
    if uri.startswith('data:'):
        header, data = uri.split(',', 1)
        return base64.b64decode(data) if header.endswith(';base64') else unquote_to_bytes(data)
    return (folder/unquote(uri)).read_bytes()


def _packed_image(source, gltf, info):
    from PIL import Image
    image = gltf['images'][gltf['textures'][info['index']]['source']]
    if 'uri' in image:
        data = _uri_data(image['uri'], source.parent)
    else:
        view = gltf['bufferViews'][image['bufferView']]
        buffer = gltf['buffers'][view['buffer']]
        offset, size = view.get('byteOffset', 0), view['byteLength']
        if 'uri' in buffer:
            data = _uri_data(buffer['uri'], source.parent)[offset:offset+size]
        else:
            with source.open('rb') as stream:
                header = stream.read(20)
                stream.seek(int.from_bytes(header[12:16], 'little'), 1)
                chunk = stream.read(8)
                if chunk[4:] != b'BIN\0' or offset + size > int.from_bytes(chunk[:4], 'little'):
                    raise ValueError('Packed material image exceeds the glTF binary chunk')
                stream.seek(offset, 1)
                data = stream.read(size)
    with Image.open(BytesIO(data)) as bitmap:
        return bitmap.convert('RGB')


def prepare_materials(source, gltf, work):
    result = []
    for index, material in enumerate(gltf.get('materials', [])):
        pbr = material.get('pbrMetallicRoughness', {})
        spec = dict(name=material.get('name'), roughness=pbr.get('roughnessFactor', 1.0),
                    metalness=pbr.get('metallicFactor', 1.0), color=pbr.get('baseColorFactor', [1.,1.,1.,1.]),
                    baseTexture=pbr.get('baseColorTexture'), normal=material.get('normalTexture'),
                    emissive=material.get('emissiveTexture'), packed=pbr.get('metallicRoughnessTexture'))
        if spec['packed'] is not None:
            image = _packed_image(source, gltf, spec['packed'])
            for kind, channel in [('roughness','G'), ('metalness','B')]:
                path = work/f'material-{index}-{kind}-{channel}.png'
                plane = image.getchannel(channel)
                if spec[kind] != 1:
                    plane = plane.point([round(x*spec[kind]) for x in range(256)])
                plane.save(path)
                spec[kind+'File'] = str(path)
        result.append(spec)
    return result


def _bitmaps(rt, tex):
    if tex is None:
        return []
    if str(rt.classOf(tex)).lower() == 'bitmaptexture':
        return [tex]
    found = []
    for slot in range(1, rt.getNumSubTexmaps(tex)+1):
        found.extend(_bitmaps(rt, rt.getSubTexmap(tex, slot)))
    return found


def _uv_channel(info):
    transform = info.get('extensions', {}).get('KHR_texture_transform', {})
    return 1 + transform.get('texCoord', info.get('texCoord', 0))


def _describe(tex):
    return dict(file=Path(str(tex.filename)).name, input=str(tex.bitmap.colorSpace),
                uv=int(tex.coords.mapChannel))


def _map(rt, template, path, colorspace, info):
    tex = rt.copy(template) if template is not None else rt.Bitmaptexture()
    if template is None and 'KHR_texture_transform' in info.get('extensions', {}):
        raise ValueError('No imported UV transform to retain for '+Path(path).name)
    tex.bitmap = rt.openBitmap(str(path), colorSpace=colorspace)
    tex.coords.mapChannel = _uv_channel(info)
    return tex


def _role(rt, node, info, space):
    found = _bitmaps(rt, node)
    if not found:
        raise ValueError('Expected a bitmap for glTF texture '+str(info['index']))
    for tex in found:
        if str(tex.bitmap.colorSpace).casefold() != space.casefold():
            tex.bitmap = rt.openBitmap(str(tex.filename), colorSpace=space)
        tex.coords.mapChannel = _uv_channel(info)
    return [_describe(tex) for tex in found]


def apply_materials(rt, specs):
    native = list(rt.getClassInstances(rt.OpenPBR_Material))
    by_name = {}
    for mat in native:
        by_name.setdefault(str(mat.name), []).append(mat)
    source_names = Counter(spec['name'] for spec in specs)
    report = []
    for spec in specs:
        if source_names[spec['name']] > 1:
            report.append(dict(name=spec['name'], status='Kept native material: ambiguous source name'))
            continue
        matches = by_name.get(spec['name'], [])
        if not matches and len(specs) == len(native) == 1:
            matches = native
        if not matches:
            report.append(dict(name=spec['name'], status='No corresponding imported OpenPBR material'))
            continue
        for mat in matches:
            proof = dict(name=str(mat.name), shader=str(rt.classOf(mat)))
            raw = str(rt.ColorPipelineMgr.DataColorSpace)
            if spec['packed'] is not None:
                rough_maps = _bitmaps(rt, mat.specular_roughness_map)
                metal_maps = _bitmaps(rt, mat.base_metalness_map)
                original = rough_maps or metal_maps
                proof['imported'] = dict(roughness=[_describe(t) for t in rough_maps],
                                         metalness=[_describe(t) for t in metal_maps])
                template = original[0] if original else None
                for kind, slot in [('roughness','specular_roughness'), ('metalness','base_metalness')]:
                    texture = _map(rt, template, spec[kind+'File'], raw, spec['packed'])
                    # The generated plane already includes its linear glTF scalar.
                    setattr(mat, slot, 1.0)
                    setattr(mat, slot+'_map', texture)
                    setattr(mat, slot+'_map_on', True)
                    bound = getattr(mat, slot+'_map')
                    proof[kind] = dict(_describe(bound), factor=spec[kind])
                    if (not getattr(mat, slot+'_map_on') or Path(str(bound.filename)) != Path(spec[kind+'File'])
                            or proof[kind]['input'].casefold() != raw.casefold()
                            or proof[kind]['uv'] != _uv_channel(spec['packed'])):
                        raise RuntimeError('Max failed to retain the source '+kind+' channel')
            else:
                mat.specular_roughness, mat.base_metalness = spec['roughness'], spec['metalness']
                proof.update(roughness=float(mat.specular_roughness), metalness=float(mat.base_metalness))
            if spec['normal'] is not None:
                # A glTF image can be referenced both as data and as color. Give
                # the normal branch its own bitmap so the color role stays intact.
                normal = rt.copy(mat.bump_map)
                mat.bump_map = normal
                proof['normal'] = _role(rt, normal.normal_map, spec['normal'], raw)
                normal.flipred, normal.flipgreen = False, True
                proof['normalFlipGreen'] = bool(normal.flipgreen)
            for key, slot in [('baseTexture','base_color_map'), ('emissive','emission_color_map')]:
                if spec[key] is not None:
                    proof[key] = _role(rt, getattr(mat, slot), spec[key], 'sRGB')
            if spec['baseTexture'] is None:
                factor = spec['color']
                if hasattr(mat.base_color, 'r'):
                    mat.base_color = rt.Color(*(v*255 for v in factor[:3]))
                else:
                    mat.base_color = rt.Point4(*factor)
                color = mat.base_color
                rgb = ([float(getattr(color, k))/255 for k in 'rgb'] if hasattr(color, 'r')
                       else [float(getattr(color, k)) for k in 'xyz'])
                proof['baseColor'] = rgb
                if any(abs(a-b) > 1e-5 for a,b in zip(rgb, factor)):
                    raise RuntimeError('OpenPBR base color differs from the glTF factor')
            report.append(proof)
    return report
