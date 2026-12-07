FROM mcr.microsoft.com/dotnet/sdk:10.0-noble AS build
WORKDIR /src
COPY JobsAndReporting.csproj ./
RUN dotnet restore "JobsAndReporting.csproj"
COPY . .
ARG SERVICE_VERSION=1.0.0
RUN dotnet publish "JobsAndReporting.csproj" -c Release --no-restore -o /app/publish /p:UseAppHost=false /p:InformationalVersion="$SERVICE_VERSION"

FROM mcr.microsoft.com/dotnet/runtime:10.0-noble AS final
WORKDIR /app
COPY --from=build /app/publish .
USER $APP_UID
ENTRYPOINT ["dotnet", "JobsAndReporting.dll"]
