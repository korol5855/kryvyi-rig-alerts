FROM golang:1.23-alpine AS build
WORKDIR /src
COPY go.mod ./
COPY main.go ./
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /dtek-proxy ./main.go

FROM alpine:3.21
RUN addgroup -S proxy && adduser -S -G proxy proxy
COPY --from=build /dtek-proxy /usr/local/bin/dtek-proxy
USER proxy
ENV PORT=3128
EXPOSE 3128
ENTRYPOINT ["/usr/local/bin/dtek-proxy"]
