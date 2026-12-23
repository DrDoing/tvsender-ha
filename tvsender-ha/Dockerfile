ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pil python3-numpy python3-websocket python3-psycopg2 ffmpeg fonts-dejavu-core tzdata \
        mesa-va-drivers vainfo \
    && rm -rf /var/lib/apt/lists/*

COPY app /opt/tv_sender/app
# hls.js fuer Browser ohne eigenes HLS (PC); der VIDAA-Browser braucht es nicht.
ADD https://cdn.jsdelivr.net/npm/hls.js@1.5.20/dist/hls.light.min.js /opt/tv_sender/app/web/hls.light.min.js
COPY run.sh /run.sh
RUN chmod a+x /run.sh && chmod 644 /opt/tv_sender/app/web/hls.light.min.js

# Der Supervisor reicht die Version aus config.yaml als BUILD_VERSION herein.
ARG BUILD_VERSION
ENV TV_SENDER_VERSION=${BUILD_VERSION}

WORKDIR /opt/tv_sender
CMD [ "/run.sh" ]
