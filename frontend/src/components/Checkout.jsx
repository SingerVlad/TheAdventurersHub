import { useEffect, useRef, useState } from 'react';
import { api } from '../api';

const reconciliationMessage = 'Estamos verificando y activando tu Pase Aventurero Total con Flow.';
const validityFormatter = new Intl.DateTimeFormat('es-CL', {
  dateStyle: 'long',
  timeStyle: 'short',
  timeZone: 'America/Santiago',
});

const returnErrorMessages = new Map([
  ['token_invalido', 'No recibimos un identificador válido desde la pasarela de pagos. Revisa el estado de tu suscripción en tu perfil.'],
  ['verificacion_pendiente', 'La confirmación con Flow sigue en verificación. Consulta tu perfil en unos segundos para ver el estado actualizado de tu pase.'],
  ['orden_no_encontrada', 'No encontramos una orden de compra asociada a esta transacción.'],
]);

const paymentMessages = {
  pendiente: 'El pago está pendiente de confirmación.',
  en_proceso: reconciliationMessage,
  en_reconciliacion: reconciliationMessage,
  pagada: 'El servidor confirmó el pago.',
  rechazada: 'El pago fue rechazado.',
  anulada: 'El pago fue cancelado.',
  cancelada: 'El pago fue cancelado.',
  fallida: 'No se pudo completar el pago.',
};

export default function Checkout({ orderCode, returnError }) {
  const [plans, setPlans] = useState(null);
  const [email, setEmail] = useState('');
  const [order, setOrder] = useState(null);
  const [loading, setLoading] = useState(!returnError || Boolean(orderCode));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const purchaseInProgress = useRef(false);

  useEffect(() => {
    if (returnError && !orderCode) return;
    const controller = new AbortController();
    const path = orderCode ? `/ordenes/${encodeURIComponent(orderCode)}` : '/planes';

    api.get(path, { signal: controller.signal })
      .then(({ data }) => {
        if (controller.signal.aborted) return;
        if (orderCode) setOrder(data.orden);
        else setPlans(data.planes);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setError(orderCode ? 'No se pudo consultar la orden.' : 'No se pudieron cargar los planes.');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [orderCode, returnError, attempt]);

  function refresh() {
    setLoading(true);
    setError('');
    setAttempt((current) => current + 1);
  }

  async function startCheckout(event) {
    event.preventDefault();
    if (purchaseInProgress.current) return;
    const planId = event.currentTarget.dataset.planId;
    purchaseInProgress.current = true;
    setSubmitting(true);
    setError('');

    try {
      const { data } = await api.post('/pagos/flow/iniciar', { plan_id: planId, email: email.trim() });
      const checkoutUrl = new URL(data.url_pago);
      if (
        checkoutUrl.origin !== 'https://sandbox.flow.cl' ||
        checkoutUrl.username || checkoutUrl.password
      ) {
        throw new Error('Invalid Sandbox checkout URL');
      }
      window.location.assign(checkoutUrl.href);
    } catch (failure) {
      const response = failure.response;
      setError(
        [400, 409, 503].includes(response?.status) && typeof response.data?.error === 'string'
          ? response.data.error
          : 'No se pudo abrir el checkout de Flow Sandbox. Revisa la conexión e inténtalo de nuevo.',
      );
      purchaseInProgress.current = false;
      setSubmitting(false);
    }
  }

  const paymentApplied = order?.estado === 'pagada' && order.activacion_estado === 'aplicada';
  const displayState = order?.estado === 'pendiente' && order.requiere_reconciliacion
    ? 'en_reconciliacion'
    : order?.estado;
  const validity = paymentApplied && [order.vigencia_otorgada_hasta, order.suscripcion_activa_hasta]
    .find((value) => typeof value === 'string' && Number.isFinite(Date.parse(value)));

  return (
    <section className="my-8 w-full max-w-lg rounded-xl border border-fantasy-wood bg-gray-900 p-6 text-fantasy-paper">
      <h1 className="mb-4 text-2xl font-bold text-fantasy-gold">
        {orderCode || returnError ? 'Estado del pago' : 'Suscripción'}
      </h1>
      {loading && <p role="status">{orderCode ? 'Consultando la orden…' : 'Cargando planes…'}</p>}
      {error && <p role="alert" className="my-3 text-red-300">{error}</p>}
      {!loading && returnError && !orderCode && (
        <p role="alert">
          {returnErrorMessages.get(returnError) ??
            'No se pudo verificar el retorno de Flow. Si ya iniciaste un pago, verifica su estado antes de volver a comprar.'}
        </p>
      )}
      {!loading && !error && order && (
        <div role="status">
          <p className="font-bold">
            {paymentMessages[displayState] || 'El estado del pago todavía no está disponible.'}
          </p>
          {order.estado === 'pagada' && order.activacion_estado !== 'aplicada' && (
            <p>La activación de la suscripción sigue pendiente.</p>
          )}
          {validity && (
            <p>Vigencia hasta el <time dateTime={validity}>{validityFormatter.format(new Date(validity))}</time> (hora de Chile).</p>
          )}
          <p className="mt-2 break-all text-sm">Orden {order.orden_comercio}</p>
        </div>
      )}
      {!loading && (orderCode || (!plans && error)) && (
        <button type="button" onClick={refresh} className="mt-4 rounded bg-fantasy-wood px-4 py-2 font-bold text-white">
          {orderCode ? 'Actualizar estado' : 'Volver a cargar'}
        </button>
      )}
      {plans?.length === 0 && <p>No hay planes disponibles.</p>}
      {plans?.map((plan) => (
        <form key={plan.id} data-plan-id={plan.id} onSubmit={startCheckout} className="mt-4 space-y-3">
          <h2 className="text-lg font-bold">{plan.nombre}</h2>
          <p>{new Intl.NumberFormat('es-CL', { style: 'currency', currency: plan.moneda }).format(plan.monto)} por {plan.duracion_dias} días</p>
          <label className="block">
            Correo para el pago
            <input type="email" value={email} onChange={(event) => setEmail(event.target.value)}
              className="mt-1 block w-full rounded border border-fantasy-wood bg-black p-2 text-white"
              placeholder="Opcional si ya está registrado" disabled={submitting} />
          </label>
          <button type="submit" disabled={submitting} className="rounded bg-fantasy-wood px-4 py-2 font-bold text-white disabled:opacity-50">
            {submitting ? 'Creando orden…' : 'Ir a Flow Sandbox'}
          </button>
        </form>
      ))}
    </section>
  );
}
