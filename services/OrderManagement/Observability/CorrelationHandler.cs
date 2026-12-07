using System.Diagnostics;

namespace PaymentAgent.Observability;

public sealed class CorrelationHandler(IHttpContextAccessor accessor) : DelegatingHandler
{
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,
        CancellationToken cancellationToken)
    {
        var state = accessor.HttpContext?.Items[typeof(RequestLogState)] as RequestLogState;
        if (state is not null)
        {
            request.Headers.Remove("X-Correlation-ID");
            request.Headers.TryAddWithoutValidation("X-Correlation-ID", state.CorrelationId);
        }

        var started = Stopwatch.GetTimestamp();
        HttpResponseMessage? response = null;
        Exception? failure = null;
        try
        {
            response = await base.SendAsync(request, cancellationToken);
            return response;
        }
        catch (Exception exception)
        {
            failure = exception;
            throw;
        }
        finally
        {
            state?.Dependencies.Enqueue(new DependencyCall(request.RequestUri?.Host, request.Method.Method,
                response is null ? null : (int)response.StatusCode, Stopwatch.GetElapsedTime(started).TotalMilliseconds,
                failure?.GetType().Name));
        }
    }
}
