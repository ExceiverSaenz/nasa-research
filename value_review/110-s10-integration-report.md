# Informe · Integración de S10 en el flujo de OCR

**Fecha** · 2026-12-24
**Rama** · `claude/s10-text-detector`, desde `7ae7e8d`. El flujo original sigue en `claude/ocr-errors-tables-equations-216260` (PR 38), sin cambios.
**Referencia** · [107](107-paddle-specification.md) (reglas), [108](108-paddle-service-contract.md) (contratos), ADR-050

## 1. Resultado

- **S10 es ahora el único detector de errores de texto en esta rama.** Funciona sin intervención humana, desde el PDF hasta el resultado.
- **Toma las mismas decisiones que la versión congelada**, salvo en un bloque de los 4.865 (B1543, sección 3).
- **Nunca corrige texto.** Conserva el de Paddle y marca lo dudoso.
- **Tablas y fórmulas dan el mismo resultado que antes.**
- **Funciona con los modelos reales en GPU,** con PDF digitales y un escaneado (sección 5). Las imágenes de Docker no se han construido.

## 2. Flujo anterior y flujo integrado

| | Anterior (PR 38) | S10 |
|---|---|---|
| Fuentes | PDF o *spotting*, solo una | PDF, *spotting*, MinerU, docTR, imagen de la página y Jev |
| Decisión | Cualquier diferencia marca | Reglas, modelo congelado de 3 variables y Jev, que solo puede quitar marcas |
| Consultas | Ninguna adicional | Solo si pueden cambiar la decisión |
| Si algo falla | Un fallo de *spotting* perdía el artículo | El artículo termina y lo no comprobado queda dudoso |
| Trazabilidad | Motivo de cada bloque marcado | Además, `text_trace.json` con cada bloque |
| Servicios de más | Ninguno | MinerU con vLLM, docTR y Jev |

| | Bloques | Errores detectados | Graves detectados | Falsas alarmas | Coste ponderado |
|---|---:|---:|---:|---:|---:|
| Tensile, anterior | 2.908 | 75/88 | 21/26 | 228 | 496 |
| Tensile, S10 integrado | 2.908 | **80/88** | **26/26** | **90** | **98** |
| SiC, anterior | 1.957 | **94/101** | 19/21 | 190 | 235 |
| SiC, S10 integrado | 1.957 | 92/101 | 19/21 | **102** | **149** |

- Coste: 1 por error menor perdido o falsa alarma, 20 por error relevante perdido y 100 por crítico perdido.
- **En SiC, S10 detecta 2 errores menores menos que el anterior**, a cambio de 88 falsas alarmas menos.
- S10 se diseñó con Tensile, así que esas cifras son optimistas. SiC no se usó para diseñarlo.

## 3. Equivalencia con S10 congelado

`detector/validar_s10.py` (fuera del repositorio) pasa los PDF y las lecturas guardadas por el código de producción.

| Comprobación | Resultado |
|---|---|
| SiC, 1.957 unidades | 0 decisiones distintas |
| Tensile, 2.899 unidades de un solo bloque | 0 decisiones distintas |
| Tensile, 9 unidades de varios bloques | 1 distinta: B1543 |
| Condicional frente a consultar todo | 0 distintas en 4.856 unidades |
| Fórmulas frente al detector original | Idénticas: 76 en Tensile y 49 en SiC |
| Tablas (`validar_servicio.py`) | 61 tablas, 0 diferencias; 8 de 10 corregidas |

**B1543.** El experimento unió dos bloques de Paddle en una unidad y la marcó. La aplicación los mira por separado y acepta los dos. El texto era correcto, así que hay una falsa alarma menos: 90 en vez de 91.

**Consultas**, con *spotting* ya hecho:

| | Páginas de MinerU | Páginas de docTR | Textos de Jev |
|---|---:|---:|---:|
| Tensile, previsto → integrado | 173 → 189 | 35 → 56 | 151 → 178 |
| SiC, previsto → integrado | 102 → 102 | 23 → 26 | 261 → 250 |

Hay dos causas. El experimento conocía todas las lecturas por adelantado y la aplicación no: un símbolo dudoso queda pendiente hasta que responde cada lector. Además, en Tensile la aplicación revisa 248 bloques que no se midieron.

En Tensile, 26 textos de Jev no tenían nota guardada. Solo uno pertenece a un bloque medido, y su decisión no cambia.

## 4. Fallos

Los artículos reales, con servicios apagados. En todos los casos terminan sin ayuda.

| Servicio apagado | Tensile: dudosos | Tensile: errores | SiC: dudosos | SiC: errores |
|---|---:|---:|---:|---:|
| Ninguno | 170 | 80/88 | 194 | 92/101 |
| Jev | 187 | 81 | 219 | 94 |
| docTR | 204 | 81 | 234 | 94 |
| *Spotting* | 754 | 86 | 506 | 94 |
| MinerU | 844 | 86 | 600 | 94 |
| MinerU, docTR y Jev | 854 | 86 | 602 | 94 |
| Los cuatro | 999 | 86 | 649 | 96 |

- **Los errores suben porque se marca mucho más, no porque se detecte mejor.** MinerU y *spotting* son los dos servicios que más importan.
- Son cifras máximas: sin una lectura aparecen preguntas a Jev que nunca se midieron, y sin nota Jev no puede quitar la marca.
- **Ningún bloque que S10 marca pasa a aceptarse por un fallo.** Se comprueba también en las pruebas automáticas.
- Se probaron servicios apagados, lentos, con respuestas a medias o sin sentido, *spotting* caído y un error interno del detector.

## 5. Prueba real en GPU

El 24 de diciembre de 2026, en un pod con una RTX A6000 de 48 GB. Los cinco servicios se instalaron con las mismas órdenes que los Dockerfile y los PDF se enviaron por HTTP, como hace la aplicación. Los lectores de tablas no se usaron.

| PDF | Páginas | Bloques | Dudosos | Errores conocidos marcados | Decisiones distintas de las lecturas guardadas | Segundos |
|---|---:|---:|---:|---:|---:|---:|
| Tensile 2, digital (incluye 60 s de carga de MinerU) | 5 | 65 | 8 | 2 de 2 | 0 | 161 |
| Tensile 8, digital | 11 | 159 | 19 | 12 de 12 | 1 | 115 |
| SiC 1, escaneado | 26 | 279 | 14 | 3 de 3 | 1 | 126 |
| Tensile 8, sin MinerU | 11 | 159 | 154 | – | – | 112 |
| Tensile 8, sin MinerU, docTR ni Jev | 11 | 159 | 154 | – | – | 82 |

- **Las dos decisiones distintas eran falsas alarmas** que ahora se aceptan. MinerU leyó un carácter de otra forma; el texto de Paddle era el mismo.
- **Con servicios apagados, el artículo termina** y ningún bloque dudoso pasa a aceptarse. Tensile 8 es un caso extremo: 154 de sus 159 bloques necesitan a MinerU.
- **Paddle también varía:** al leer tres veces Tensile 8, cambiaron algunos caracteres en 4 de unos 160 bloques.
- **Recursos:** 33 GB de GPU y 17 GB de RAM como máximo, con los cinco servicios.
- **Tiempo:** es el del proceso completo, no solo el de S10. En los experimentos, S10 añadía 1,3 segundos por página, unos 0,25 $ por 1.000 páginas, con *spotting* ya hecho.
- Los tres lectores de tablas van aparte, con unos 16 GB cada uno. Nada de esto cabe en el portátil de 6 GB.

**Dos ajustes salieron de la prueba.** MinerU reserva GPU por su cuenta, así que ahora se limita con `MINERU_ENGINE_GPU_MEMORY`. Y la traza ya no repite el nombre de una lectura pedida dos veces.

## 6. Pruebas

Pasan todas: 51 del servicio de Paddle, 424 de la aplicación (una omitida) y 97 de la interfaz.

| Conjunto | Contenido |
|---|---|
| `test_engine.py` | 4.856 unidades medidas, solo con indicadores y sin texto de artículos: decisión, parada anticipada y fallos |
| `test_text.py` | Páginas sintéticas digitales y escaneadas; ningún acceso a etiquetas ni rutas del experimento |
| `test_readers.py` | Clientes y operaciones de MinerU y docTR, con sus librerías simuladas |
| `test_server.py` | Un PDF por todo el servicio de Paddle, con el modelo simulado |
| `test_tables.py` | Las tablas, sin cambios |
| Aplicación e interfaz | 424 pruebas de Python y 97 de la interfaz, que no cambia |

## 7. Limitaciones y riesgos

| | Consecuencia |
|---|---|
| Las imágenes de Docker no se han construido | Sus órdenes de instalación funcionaron en el pod, pero la imagen puede fallar por otra cosa |
| El servidor del modelo de Paddle ocupa la mitad de la GPU | En el pod se limitó al 25 %. Al compartir GPU hay que poner `REVIEW_PADDLE_MODEL_GPU_MEMORY=0.25` |
| No se registró la versión exacta de Jev al medir | Se fijó la última publicada antes de las mediciones; no se puede demostrar que sea la misma |
| Una lectura nueva puede variar | La equivalencia exacta solo vale con las lecturas guardadas: en el pod cambiaron 2 de 503 decisiones |
| **Un bloque que ningún lector encuentra se marca** | S10 congelado lo aceptaba. Se cambió el 27 de diciembre (sección 9) |
| 248 bloques de Tensile sin medir | S10 marca 85 y el anterior 91. No se sabe cuántos son errores |
| Párrafos partidos entre columnas | Paddle pone todo el texto en la primera caja, y suelen quedar marcados |
| Siguen sin detectarse 8 errores en Tensile y 9 en SiC | 2 de los de SiC son graves |
| Las fórmulas usan la regla anterior | S10 no se midió en ellas |
| Los servicios no tienen contraseña | Solo deben estar en una red privada |
| La reserva SiC ya se usó | Sirve para regresiones, no para validar cambios nuevos |

## 8. Línea base para la tercera iteración

- **Versión:** esta rama; modelo `f8f434906b5423da…`, servicio `1.8+paddleocr-3.8.0+s10`.
- **Cifras de partida:** las de S10 en la sección 2.
- **Control:** si cambia una regla o un umbral, fallan `test_engine.py` o `validar_s10.py`.

Trabajo posterior, no incluido aquí:

1. Unir los párrafos partidos antes de comparar.
2. Tratar los símbolos parecidos.
3. Cambiar el uso de Jev.
4. Comparar la extracción de datos entre las dos ramas, cuando esté lista la referencia.

## 9. Cambios tras la revisión (27 de diciembre de 2026)

Las secciones 1 a 6 describen la versión del 24 de diciembre. Después se cambiaron dos decisiones. El modelo congelado es el mismo.

| Caso | Antes | Ahora | Efecto en lo medido |
|---|---|---|---|
| Paddle deja vacío un bloque y la página tiene texto | Aceptado | Dudoso | Ninguno: no hay casos |
| Ni el PDF, ni MinerU, ni *spotting* tienen el texto | Aceptado | Dudoso | Tensile: 2 falsas alarmas más (de 90 a 92; coste, de 98 a 100). SiC: ninguno. En los 248 bloques sin medir, 5 dudosos más (de 85 a 90) |

Las demás decisiones de los 4.865 bloques medidos son las mismas, y tablas y fórmulas no cambian.

También se corrigió cómo se tratan los fallos: Jev puede fallar en un solo texto, un servicio puede colgarse o estar cargando, docTR se reinicia si no carga y MinerU no abre dos PDF a la vez.

### Prueba en GPU de esta versión (29 de diciembre de 2026)

Misma GPU y mismos documentos que en la sección 5. Los 17 errores conocidos quedan marcados. Después se provocaron los fallos:

| Prueba | Resultado |
|---|---|
| Bloque vacío y texto inventado, en una página digital y otra escaneada | Los dos dudosos, por `EST` y `SF` |
| Ocho peticiones a la vez a MinerU | Ningún fallo; mismo texto que de una en una |
| MinerU colgado (espera reducida a 1 minuto) | Una sola petición; el documento termina en 170 s con 154 de 159 bloques dudosos |
| docTR cargando durante 40 s | Se le espera; 12 de 12 errores y ninguna lectura fallida |
| docTR sin memoria en la GPU | El proceso termina con código 1; con memoria, el arranque siguiente funciona |
| Jev recibe una imagen que no lo es | Responde `forward_error`, el caso que ahora cuenta como fallo |

- **Tiempos:** Tensile 2, 163 s; Tensile 8, 105 s; SiC 1, 119 s. Con los fallos provocados, hasta 35 GB de GPU.
- **Las lecturas varían un poco entre ejecuciones.** Frente a las guardadas cambian 4 de 503 decisiones, todas en bloques correctos: 2 dudosos más y 2 menos.
- **Sin probar:** las imágenes de Docker y el reinicio automático de Compose.
