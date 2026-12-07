using System.Collections.Concurrent;
using System.Diagnostics;
using Elastic.CommonSchema;
using Microsoft.AspNetCore.Routing;
using Log = Serilog.Log;
using Serilog.Context;
using Serilog.Events;

namespace PaymentAgent.Observability;

public sealed class ExceptionLoggingMiddleware(RequestDelegate next)
{
    public async Task InvokeAsync(HttpContext context)
    {
        var started = Stopwatch.GetTimestamp();
        Exception? failure = null;
        var aborted = false;
        var correlationId = GetCorrelationId(context);
        var state = new RequestLogState(correlationId);
        context.Items[typeof(RequestLogState)] = state;
        context.Response.OnStarting(() =>
        {
            context.Response.Headers["X-Correlation-ID"] = correlationId;
            return Task.CompletedTask;
        });

        using var correlationScope = LogContext.PushProperty("CorrelationId", correlationId);
        using var requestScope = LogContext.PushProperty("RequestId", context.TraceIdentifier);
        try
        {
            await next(context);
        }
        catch (OperationCanceledException exception) when (context.RequestAborted.IsCancellationRequested)
        {
            failure = exception;
            aborted = true;
            if (!context.Response.HasStarted)
            {
                context.Response.StatusCode = 499;
            }
        }
        catch (Exception exception)
        {
            failure = exception;
            var statusCode = exception is DependencyUnavailableException ? 503
                : exception is BadHttpRequestException badRequest ? badRequest.StatusCode : 500;
            if (context.Response.HasStarted)
            {
                aborted = true;
                context.Abort();
            }
            else
            {
                context.Response.Clear();
                context.Response.StatusCode = statusCode;
                var error = statusCode == 503 ? "Dependency unavailable."
                    : statusCode < 500 ? "Invalid request." : "An unexpected error occurred.";
                try
                {
                    await context.Response.WriteAsJsonAsync(new { error }, CancellationToken.None);
                }
                catch (Exception responseException) when (responseException is IOException or OperationCanceledException)
                {
                    aborted = true;
                    context.Abort();
                }
            }
        }
        finally
        {
            var statusCode = context.Response.StatusCode;
            var level = failure is OperationCanceledException && context.RequestAborted.IsCancellationRequested
                ? LogEventLevel.Warning
                : statusCode >= 500 || (failure is not null && statusCode < 400) ? LogEventLevel.Error
                : statusCode >= 400 ? LogEventLevel.Warning
                : LogEventLevel.Information;
            var route = (context.GetEndpoint() as RouteEndpoint)?.RoutePattern.RawText ?? "[unmatched]";
            Log.ForContext<ExceptionLoggingMiddleware>()
                .ForContext(LogTemplateProperties.EventAction, "http.request.completed")
                .ForContext(LogTemplateProperties.EventOutcome,
                    failure is not null || statusCode >= 400 || aborted ? "failure" : "success")
                .ForContext("ResponseAborted", aborted)
                .ForContext("Dependencies", state.Dependencies.Take(16).ToArray(), destructureObjects: true)
                .Write(level, failure,
                    "HTTP {RequestMethod} {RequestPath} responded {StatusCode} in {ElapsedMilliseconds:0.000} ms",
                    context.Request.Method, route, statusCode, Stopwatch.GetElapsedTime(started).TotalMilliseconds);
        }
    }

    private static string GetCorrelationId(HttpContext context)
    {
        var candidate = context.Request.Headers["X-Correlation-ID"];
        if (candidate.Count == 1 && candidate[0] is { Length: > 0 and <= 64 } value
            && value.All(character => char.IsAsciiLetterOrDigit(character) || character is '-' or '_' or '.'))
        {
            return value;
        }

        return Guid.NewGuid().ToString("N");
    }
}

internal sealed class RequestLogState(string correlationId)
{
    public string CorrelationId { get; } = correlationId;
    public ConcurrentQueue<DependencyCall> Dependencies { get; } = new();
}

internal sealed record DependencyCall(string? Service, string Method, int? StatusCode,
    double ElapsedMilliseconds, string? ErrorType);

public sealed class DependencyUnavailableException(Exception? innerException = null)
    : Exception("Dependency unavailable.", innerException);
