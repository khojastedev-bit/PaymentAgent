FROM mcr.microsoft.com/dotnet/sdk:10.0-noble AS build
WORKDIR /src
COPY PolicyManagement.csproj Version.props ./
RUN dotnet restore "PolicyManagement.csproj"
COPY . .
ARG SOURCE_REVISION
ARG SERVICE_VERSION=0.1.0
RUN dotnet publish "PolicyManagement.csproj" -c Release --no-restore -o /app/publish /p:UseAppHost=false /p:SourceRevisionId="$SOURCE_REVISION" /p:Version="$SERVICE_VERSION"

FROM mcr.microsoft.com/dotnet/aspnet:10.0-noble AS final
USER root
RUN sed -i 's|http://|https://|g' /etc/apt/sources.list.d/ubuntu.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
ENV ASPNETCORE_HTTP_PORTS=8080
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=12 \
    CMD curl --fail --silent --show-error --max-time 2 http://127.0.0.1:8080/healthz || exit 1
WORKDIR /app
COPY --from=build /app/publish .
USER $APP_UID
ENTRYPOINT ["dotnet", "PolicyManagement.dll"]
