# CSIR Dev Hub - .NET 8 + Java 21 workspace (on the Ubuntu Server image)
ARG BASE=csir-devhub/ubuntu-server:24.04
FROM ${BASE}
USER root
ENV DEBIAN_FRONTEND=noninteractive DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
RUN apt-get update && apt-get install -y --no-install-recommends dotnet-sdk-8.0 openjdk-21-jdk-headless maven gradle \
    && rm -rf /var/lib/apt/lists/*
LABEL org.csir.devhub.image="dotnet-java"
USER coder
WORKDIR /home/coder
