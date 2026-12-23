# Adapted from https://github.com/ankitects/anki/tree/main/docs/syncserver, without its root entrypoint.
FROM rust:1.97.1-alpine3.23 AS builder

ARG ANKI_VERSION=26.11

RUN apk add --no-cache build-base protobuf
RUN cargo install --git https://github.com/ankitects/anki.git --tag "${ANKI_VERSION}" --root /anki-server --locked anki-sync-server

FROM alpine:3.25

COPY --from=builder /anki-server/bin/anki-sync-server /usr/local/bin/anki-sync-server

ENV SYNC_BASE=/anki_data
EXPOSE 8080
USER 1000:1000
CMD ["anki-sync-server"]
