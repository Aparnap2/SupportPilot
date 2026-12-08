-- Run 10 remediation: RLS for tenant-derived child tables.
--
-- These tables have no `organization_id` column; their tenant is derived
-- from a parent row (cart, order, product) or from the user's membership.
-- Policies use EXISTS subqueries, which are themselves subject to the parent
-- table's RLS — so a child row is visible only if its parent is visible.
--
-- Safe to re-run: every block is guarded by table/column existence checks.
-- Runtime note: these policies only take effect for a non-superuser role
-- (app_user). The postgres superuser bypasses RLS by design.

-- 1. cart_items → carts
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='cart_items')
       AND EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public' AND table_name='carts' AND column_name='organization_id') THEN
        EXECUTE 'ALTER TABLE cart_items ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE cart_items FORCE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON cart_items';
        EXECUTE $p$
            CREATE POLICY tenant_isolation ON cart_items
            USING (EXISTS (
                SELECT 1 FROM carts c
                WHERE c.id = cart_items.cart_id
                  AND c.organization_id = current_setting('app.tenant_id', true)
            ))
            WITH CHECK (EXISTS (
                SELECT 1 FROM carts c
                WHERE c.id = cart_items.cart_id
                  AND c.organization_id = current_setting('app.tenant_id', true)
            ))
        $p$;
    END IF;
END
$$;

-- 2. refunds → "Order"
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='refunds')
       AND EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public' AND table_name='Order' AND column_name='organization_id') THEN
        EXECUTE 'ALTER TABLE refunds ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE refunds FORCE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON refunds';
        EXECUTE $p$
            CREATE POLICY tenant_isolation ON refunds
            USING (EXISTS (
                SELECT 1 FROM "Order" o
                WHERE o.id = refunds.order_id
                  AND o.organization_id = current_setting('app.tenant_id', true)
            ))
            WITH CHECK (EXISTS (
                SELECT 1 FROM "Order" o
                WHERE o.id = refunds.order_id
                  AND o.organization_id = current_setting('app.tenant_id', true)
            ))
        $p$;
    END IF;
END
$$;

-- 3. order_refunds → "Order"
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='order_refunds')
       AND EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public' AND table_name='Order' AND column_name='organization_id') THEN
        EXECUTE 'ALTER TABLE order_refunds ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE order_refunds FORCE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON order_refunds';
        EXECUTE $p$
            CREATE POLICY tenant_isolation ON order_refunds
            USING (EXISTS (
                SELECT 1 FROM "Order" o
                WHERE o.id = order_refunds.order_id
                  AND o.organization_id = current_setting('app.tenant_id', true)
            ))
            WITH CHECK (EXISTS (
                SELECT 1 FROM "Order" o
                WHERE o.id = order_refunds.order_id
                  AND o.organization_id = current_setting('app.tenant_id', true)
            ))
        $p$;
    END IF;
END
$$;

-- 4. product_embeddings → "Product"
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='product_embeddings')
       AND EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public' AND table_name='Product' AND column_name='organization_id') THEN
        EXECUTE 'ALTER TABLE product_embeddings ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE product_embeddings FORCE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON product_embeddings';
        EXECUTE $p$
            CREATE POLICY tenant_isolation ON product_embeddings
            USING (EXISTS (
                SELECT 1 FROM "Product" p
                WHERE p.id = product_embeddings.product_id
                  AND p.organization_id = current_setting('app.tenant_id', true)
            ))
            WITH CHECK (EXISTS (
                SELECT 1 FROM "Product" p
                WHERE p.id = product_embeddings.product_id
                  AND p.organization_id = current_setting('app.tenant_id', true)
            ))
        $p$;
    END IF;
END
$$;

-- 5. commerce_events → memberships (user belongs to tenant)
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='commerce_events')
       AND EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='memberships') THEN
        EXECUTE 'ALTER TABLE commerce_events ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE commerce_events FORCE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON commerce_events';
        EXECUTE $p$
            CREATE POLICY tenant_isolation ON commerce_events
            USING (EXISTS (
                SELECT 1 FROM memberships m
                WHERE m.user_id = commerce_events.user_id
                  AND m.organization_id = current_setting('app.tenant_id', true)
            ))
            WITH CHECK (EXISTS (
                SELECT 1 FROM memberships m
                WHERE m.user_id = commerce_events.user_id
                  AND m.organization_id = current_setting('app.tenant_id', true)
            ))
        $p$;
    END IF;
END
$$;

-- 6. user_embeddings → memberships (user belongs to tenant)
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='user_embeddings')
       AND EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='memberships') THEN
        EXECUTE 'ALTER TABLE user_embeddings ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE user_embeddings FORCE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON user_embeddings';
        EXECUTE $p$
            CREATE POLICY tenant_isolation ON user_embeddings
            USING (EXISTS (
                SELECT 1 FROM memberships m
                WHERE m.user_id = user_embeddings.user_id
                  AND m.organization_id = current_setting('app.tenant_id', true)
            ))
            WITH CHECK (EXISTS (
                SELECT 1 FROM memberships m
                WHERE m.user_id = user_embeddings.user_id
                  AND m.organization_id = current_setting('app.tenant_id', true)
            ))
        $p$;
    END IF;
END
$$;

-- 7. agent_notifications → direct organization_id (column added by agent-core
--    migration 008; guarded so this migration is safe if run before it).
DO $$
BEGIN
    IF EXISTS (
        SELECT FROM information_schema.columns
        WHERE table_schema='public' AND table_name='agent_notifications' AND column_name='organization_id'
    ) THEN
        EXECUTE 'ALTER TABLE agent_notifications ENABLE ROW LEVEL SECURITY';
        EXECUTE 'ALTER TABLE agent_notifications FORCE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON agent_notifications';
        EXECUTE $p$
            CREATE POLICY tenant_isolation ON agent_notifications
            USING (organization_id = current_setting('app.tenant_id', true))
            WITH CHECK (organization_id = current_setting('app.tenant_id', true))
        $p$;
    END IF;
END
$$;
