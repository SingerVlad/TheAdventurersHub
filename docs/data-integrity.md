# Verificación de integridad referencial

Se añadió `tests/fixtures/model-integrity.json` con dos usuarios, una campaña, un asset y un log, todos ficticios. La prueba comprueba que `campanas.dm_id`, `campanas.jugadores[]`, `assets.usuario_id`, `assets.campana_id` y `logs_generacion.usuario_id` apunten a identificadores existentes.

Ejecución local:

```powershell
python -m unittest tests.test_model_fixtures
```

Resultado verificado: las referencias del fixture resuelven. Este ejercicio valida el conjunto ficticio y el contrato documentado; no consulta una base de datos desplegada ni demuestra claves foráneas, ya que MongoDB no las impone. El detalle de campaña y el guardado de assets validan la membresía y existencia mediante la API.
