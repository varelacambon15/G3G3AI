"""Puerto ocupado al recargar el motor: quién lo ocupa se lee igual en Windows en español e inglés."""
from g3g3ai import llama as L

ES = """
Conexiones activas

  Proto  Dirección local         Dirección remota       Estado           PID
  TCP    0.0.0.0:135            0.0.0.0:0              ESCUCHANDO      1128
  TCP    127.0.0.1:8801         0.0.0.0:0              ESCUCHANDO      4242
  TCP    127.0.0.1:8801         127.0.0.1:50321        ESTABLECIDA     4242
"""
EN = ES.replace("ESCUCHANDO", "LISTENING").replace("ESTABLECIDA", "ESTABLISHED")


def test_port_owner_parsing_is_language_independent():
    assert L._parse_netstat_owner(ES, 8801) == 4242
    assert L._parse_netstat_owner(EN, 8801) == 4242
    assert L._parse_netstat_owner(ES, 8802) == 0          # nadie escucha ahí
    assert L._parse_netstat_owner(ES, 135) == 1128
    assert L._parse_netstat_owner("", 8801) == 0
