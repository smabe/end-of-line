# When to Mock

Mock at **system boundaries** only:

- External APIs (payment, email, etc.)
- Databases (sometimes - prefer test DB)
- Time/randomness
- File system (sometimes)

Don't mock **implementation detail**: internal collaborators of the code under
test, private helpers, and anything whose shape a refactor is free to change.
That is what couples a test to structure and breaks it when behavior hasn't.

Owning the code is not the test. A protocol-injected fake of a clock, a store,
or a platform wrapper is a boundary double even though the protocol is yours —
what matters is whether the thing stands at a boundary, not who wrote it.

**A double must be able to produce the condition under test.** Before choosing
one, check that it can actually reach the state the assertion names. A fake that
only ever returns success cannot exercise the failure path, and a test built on
it passes for a reason that has nothing to do with the behavior it claims.

## Designing for Mockability

At system boundaries, design interfaces that are easy to mock:

**1. Use dependency injection**

Pass external dependencies in rather than creating them internally:

```typescript
// Easy to mock
function processPayment(order, paymentClient) {
  return paymentClient.charge(order.total);
}

// Hard to mock
function processPayment(order) {
  const client = new StripeClient(process.env.STRIPE_KEY);
  return client.charge(order.total);
}
```

**2. Prefer SDK-style interfaces over generic fetchers**

Create specific functions for each external operation instead of one generic function with conditional logic:

```typescript
// GOOD: Each function is independently mockable
const api = {
  getUser: (id) => fetch(`/users/${id}`),
  getOrders: (userId) => fetch(`/users/${userId}/orders`),
  createOrder: (data) => fetch('/orders', { method: 'POST', body: data }),
};

// BAD: Mocking requires conditional logic inside the mock
const api = {
  fetch: (endpoint, options) => fetch(endpoint, options),
};
```

The SDK approach means:
- Each mock returns one specific shape
- No conditional logic in test setup
- Easier to see which endpoints a test exercises
- Type safety per endpoint
