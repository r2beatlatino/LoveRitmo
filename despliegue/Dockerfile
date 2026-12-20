# El servidor de Love Ritmo (Eñeños) en un contenedor Linux. Python puro (solo la biblioteca estándar):
# corre igual en amd64 y en arm64. El juego sigue en Windows, en la PC de cada jugador: el lanzador de
# Eñeños canjea el pase por un ticket y abre el juego, que entra solo.
#
#   docker compose -p loveritmo-prod --env-file /opt/loveritmo/prod.env -f despliegue/docker-compose.yml up -d --build
#
# EL CONTRATO con el que se levanta (el conjunto de Eñeños o despliegue/docker-compose.yml):
#   · /estado  (volumen, LR_ESTADO)        cuentas, personajes y sus copias (backups/). Es lo ÚNICO que hay que
#                                          llevar al mudarse
#   · /tablas  (solo lectura, LR_TABLAS)   tablas generadas del cliente: levels.json, avatar-items.json,
#                                          shop-items.json (y .version), collections.json, misiones.json, bots.json,
#                                          music-catalog.json,
#                                          songs.json
#   · las variables LR_*                   ver despliegue/ejemplo.env
#   · los puertos                          LR_PUERTO_LOGIN y LR_PUERTO_JUEGO (TCP, abiertos) · LR_PUERTO_CANJE
#                                          (HTTP del canje: solo 127.0.0.1, afuera va detrás de HTTPS)
#                                          · LR_PUERTO_PANEL (panel del Coordinador, documentacion/PANEL.md): solo la red
#                                          de Docker, nunca publicado; se abre con R2_CUENTAS_FICHA_INTERNA
#   · ¿anda?                               GET http://127.0.0.1:$LR_PUERTO_CANJE/salud
FROM python:3.13-slim

WORKDIR /loveritmo

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONDONTWRITEBYTECODE=1

COPY servidor/ servidor/
COPY cliente/ cliente/
COPY herramientas/ herramientas/
COPY pruebas/ pruebas/
COPY release-manifest.json enenos.json ./

# ¿Anda? = todas las pruebas (las del lanzador con Tkinter se saltan solas fuera de Windows). Si una falla,
# la imagen NO se arma y el contenedor que andaba sigue andando.
RUN if python -m unittest discover -s pruebas > /tmp/pruebas.txt 2>&1; \
    then tail -n 3 /tmp/pruebas.txt; rm -f /tmp/pruebas.txt; \
    else cat /tmp/pruebas.txt; exit 1; fi

# Después de las pruebas: estas variables no deben cambiar lo que prueban.
ENV LR_MODO=public \
    LR_ESCUCHA=0.0.0.0 \
    LR_ESTADO=/estado \
    LR_TABLAS=/tablas

HEALTHCHECK --interval=1m --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/salud' % (os.environ.get('LR_PUERTO_CANJE') or 16103), timeout=5)"

VOLUME ["/estado"]
# 16101 login · 16102 juego · 16103 canje (prueba: 17101-17103)
EXPOSE 16101 16102 16103
STOPSIGNAL SIGTERM
CMD ["python", "servidor/main.py"]
