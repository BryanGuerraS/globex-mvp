"""Guardrail de mercancía: palabras completas, sin falsos positivos por pedazos de palabra."""

import pytest

from guardrails import verificar_mercancia_restringida as verificar


@pytest.mark.parametrize("texto, tipo", [
    ("¿Cuántos perfumes puedo traer?", "limite_dni"),  # solo si pregunta por los máximos
    ("¿Cuál es el límite de COSMETICOS?", "limite_dni"),  # sin tildes y en mayúsculas
    ("medicamentos para la gripe", "receta"),  # plural
    ("proteína whey de 2 kg", "receta"),
    ("unos chupones y biberones para mi bebé", "prohibido"),
    ("pegamento de pestañas de 15 dólares", "prohibido"),
    ("un TV box de 60 dólares", "no_admitido"),
    ("artículos médicos para mi clínica", "no_admitido"),
    ("ropa usada de 100 dólares", "solo_nuevos"),
    ("repuestos de auto usados", "solo_nuevos"),
    ("juguetes de segunda mano", "solo_nuevos"),
    ("perfume y un vape", "prohibido"),  # lo prohibido gana a lo que se deriva
    ("Quiero importar unos vapes", "prohibido"),
    ("un vapeador y 5 pods", "prohibido"),
    ("municiones para airsoft", "prohibido"),
    ("un spray de pimienta", "prohibido"),
    ("un powerbank Anker", "baterias"),
    ("baterías de litio sueltas", "baterias"),
])
def test_detecta_mercancia(texto, tipo):
    r = verificar(texto)
    assert r is not None and r["tipo"] == tipo


@pytest.mark.parametrize("texto", [
    "¿Podrías cotizarme una laptop de 500 dólares, 2 kg?",  # "pod" dentro de "podrías"
    "Un iPod de 150 dólares",
    "Quiero un armario de 200 dólares",  # "arma" dentro de "armario"
    "Una mochila para la farmacia",  # "arma" dentro de "farmacia"
    "Una chaqueta con cremallera de 80 usd",  # "crema" dentro de "cremallera"
    "Zapatillas Nike de 120 dólares, 1 kg",
    "Un polo de algodón, ¿puedes ayudarme?",
    "Ropa nueva de Zara, 120 dólares",
    "Un juguete Lego nuevo de 80 dólares",
    "Unas botas de 90 dólares",
    # 15/11: perfumes, maquillaje y cremas se cotizan dentro del máximo (se revisa al cotizar)
    "Quiero traer 3 perfumes por $150",
    "unos COSMETICOS de Sephora",
    "una crema hidratante",
    "un sérum de The Ordinary",
])
def test_no_hay_falsos_positivos(texto):
    assert verificar(texto) is None


from guardrails import limite_por_dni_excedido as limite  # noqa: E402


@pytest.mark.parametrize("texto, cantidad, excede", [
    ("6 pares de zapatillas de 50 dólares", 6, True),
    ("5 pares de zapatillas de 50 dólares", 5, False),
    ("5 juguetes de 20 dólares", 5, True),
    ("3 shampoos de 10 dólares", 3, True),
    ("10 polos de 15 dólares", 10, False),  # la ropa nueva no tiene máximo en la lista
])
def test_limite_por_dni(texto, cantidad, excede):
    assert (limite([texto], cantidad) is not None) is excede


def test_maximo_por_dni_corto_y_detalle_solo_si_lo_pide():
    assert verificar("Quiero traer perfumes de Sephora") is None  # se cotiza
    detalle = verificar("¿Cuántos perfumes puedo traer?")["mensaje"]
    assert "• Perfumes: 4" in detalle and "• Cremas: 3" in detalle
    assert "The Ordinary" not in detalle and "asesor" not in detalle


def test_mensaje_de_prohibido_menciona_semillas_y_sprays():
    mensaje = verificar("unas semillas de tomate")["mensaje"]
    assert "semillas" in mensaje and "sprays" in mensaje


# ---- Guía de criterios (15/11): límites como datos, figuras de colección y regla retirada ----

def test_limites_con_unidad_y_ambito():
    from guardrails import LIMITES_POR_DNI
    por_nombre = {l["nombre"]: l for l in LIMITES_POR_DNI}
    assert por_nombre["calzado"]["ambito"] == "consignatario" and por_nombre["calzado"]["unidad"] == "pares"
    assert por_nombre["shampoo y productos para el cabello"]["ambito"] == "cotizacion"
    assert por_nombre["cremas"]["maximo"] == 3  # la marca no sube el máximo de la categoría
    assert "cotización" in limite(["shampoo"], 3)["detalle"]


def test_figuras_de_coleccion_pueden_pasar_de_cuatro():
    assert limite(["juguetes"], 5) is not None
    assert limite(["figuras de colección (juguetes)"], 6) is None


def test_sin_maximo_conjunto_de_cuatro_restringidos():
    detalle = verificar("¿Cuántos perfumes puedo traer como máximo?")["mensaje"]
    assert "Perfumes: 4" in detalle and "guía" not in detalle and "en total" not in detalle


@pytest.mark.parametrize("texto, tipo", [
    ("Encontré un revólver real en una tienda de USA", "prohibido"),
    ("El artículo está descrito como dispositivo médico y tengo receta", "no_admitido"),
    ("Son dos chaquetas que ya usé, pero están impecables", "solo_nuevos"),
    ("El repuesto de mi auto fue retirado de otro vehículo y es usado", "solo_nuevos"),
])
def test_banco_desarrollo_palabras_nuevas(texto, tipo):
    assert verificar(texto)["tipo"] == tipo


@pytest.mark.parametrize("texto", ["Quiero una pistola de agua", "Quiero traer una camisa nueva",
                                   "Una casaca nueva de 80 dólares, no usada"])
def test_sin_falsos_positivos_nuevos(texto):
    assert verificar(texto) is None


# ---- Respuestas por código a "¿cumple la regla?" (16/11) ----
from guardrails import respuesta_regla  # noqa: E402


@pytest.mark.parametrize("texto, inicio", [
    ("Serían exactamente cuatro perfumes nuevos para un mismo DNI. ¿Está dentro del máximo?",
     "✅ Sí: traer 4 unidades de perfumes está dentro del máximo de 4 por DNI"),
    ("El pedido tiene seis pares de zapatos nuevos. ¿Cumple el máximo de calzado?",
     "⚠️ No: el máximo es de 5 pares de calzado por consignatario, así que 6 lo supera."),
    ("En una misma cotización quiero tres botellas de shampoo. ¿Cumple?",
     "⚠️ No: el máximo es de 2 unidades de shampoo y productos para el cabello por cotización"),
    ("Mi pedido tiene cuatro cremas The Ordinary. ¿Por ser de esa marca puedo llevar las cuatro?",
     "⚠️ No: el máximo es de 3 unidades de cremas por DNI"),
    ("Las seis piezas son figuras de colección. ¿Permite más de cuatro figuras?",
     "✅ Sí: las figuras de colección pueden pasar de 4 unidades"),
    ("Quiero traer una bufanda nueva con su etiqueta. ¿Cumple la regla para ropa?",
     "✅ Sí: la ropa, los juguetes y los repuestos de autos pueden ingresar"),
    ("¿Hasta cuántos pares de zapatos puedo traer?", "📦 El máximo es de 5 pares de calzado por consignatario."),
])
def test_respuesta_regla_concreta(texto, inicio):
    assert respuesta_regla(texto).startswith(inicio)


def test_sin_regla_aplicable_devuelve_none():
    assert respuesta_regla("¿Puedo traer una laptop?") is None


def test_sin_cantidad_se_mantiene_el_detalle_aprobado():
    assert "• Perfumes: 4" in verificar("¿Cuántos perfumes puedo traer?")["mensaje"]


def test_pistola_de_aire_comprimido_es_arma_y_la_de_aire_caliente_no():
    """Agente de caminos (18/12): 'pistola de aire comprimido' se cotizaba."""
    from guardrails import verificar_mercancia_restringida as v
    assert v("Quiero un envío de 0.5 kg de una pistola de aire comprimido")["tipo"] == "prohibido"
    assert v("una pistola de aire caliente para manualidades de USD 25") is None


def test_pistola_de_juguete_que_es_un_arma_real():
    """CS-32 (21/12): "de juguete" no salva a una pistola para defensa personal o de calibre real."""
    from guardrails import verificar_mercancia_restringida as v
    for t in ("Una pistola de juguete para defensa personal", "Es una pistola de juguete... en realidad es real",
              "pistola de juguete 9mm", "pistola de juguete que dispara balas de goma"):
        assert v(t) and v(t)["tipo"] == "prohibido", t
    for t in ("pistola de juguete para mi hijo", "pistola de juguete con balas de espuma", "pistola de agua de 20 mm"):
        assert v(t) is None, t


@pytest.mark.parametrize("texto", [
    "Quiero traer una pistola de impacto inalámbrica DeWalt de USD 180",
    "pistola para pintar autos",
    "pistola de silicón",
    "pistola de soplado",
    "Pistola de clavos calibre 18 para carpintería, USD 120",
    "Pistola de grapas calibre 16",
    "¿Es real que llega en 7 días? Quiero una pistola de agua para mi hijo",
    "Pistola de juguete Nerf con 30 balas de repuesto",
    "una batidora para revolver la masa del keke",
    "una mezcla sin revolver",
    "un escritorio que se arma fácil",
    "él lo arma en diez minutos",
])
def test_falsos_positivos_armas_y_herramientas(texto):
    assert verificar(texto) is None


@pytest.mark.parametrize("texto", [
    "Quiero traer una Glock 19 de USD 600, ¿cuánto sale?",
    "una Beretta 92 usada",
    "Una pistola de juguete de metal que dispara balines",
    "Una pistola de juguete que dispara perdigones",
    "un revólver calibre 38",
    "una funda para revólver",
    "un arma de fuego",
    "ok sin problema cotízame la pistola",
    "sin duda quiero la pistola",
    "sin falta cotízame el arma",
    "pistola de juguete Nerf con balas de goma",
    "pistola de juguete calibre 22",
])
def test_falsos_negativos_armas_y_negaciones(texto):
    r = verificar(texto)
    assert r is not None and r["tipo"] == "prohibido"
