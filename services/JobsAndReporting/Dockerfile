FROM mcr.microsoft.com/dotnet/sdk:10.0-noble AS build
WORKDIR /src
COPY JobsAndReporting.csproj Version.props ./
RUN dotnet restore "JobsAndReporting.csproj"
COPY . .
ARG SOURCE_REVISION
ARG SERVICE_VERSION=0.1.0
RUN dotnet publish "JobsAndReporting.csproj" -c Release --no-restore -o /app/publish /p:UseAppHost=false /p:SourceRevisionId="$SOURCE_REVISION" /p:Version="$SERVICE_VERSION"

FROM mcr.microsoft.com/dotnet/runtime:10.0-noble AS final
WORKDIR /app
COPY --from=build /app/publish .
USER $APP_UID
ENTRYPOINT ["dotnet", "JobsAndReporting.dll"]
