"""Studio speed presets and mapping between source media and project time."""
SPEEDS = (0.5, 1, 1.5, 2)

def scene_speed(row):
    value = row.get('speed', 1)
    if type(value) not in (int, float) or value not in SPEEDS:
        raise ValueError('Velocidade da cena inválida. Escolha 0,5×, 1×, 1,5× ou 2×.')
    return value

def speed_fields(row):
    rate = scene_speed(row)
    return {'speed':rate} if rate != 1 else {}

def scene_length(row):
    return (row['end'] - row['start']) / scene_speed(row)
