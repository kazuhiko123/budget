-- Запуск на восстановленном учебном дампе. Таблицы проверяются в одной транзакции.
BEGIN;
SELECT family_id, month, section, operations, total
FROM monthly WHERE family_id=1 ORDER BY month DESC,section;
SELECT id, happened, login, account, category, amount FROM journal ORDER BY id LIMIT 5;
SELECT id, amount, signed_amount FROM cashflow WHERE id IN (1,16);
SELECT count(*) AS expenses_30_days FROM recent_costs;
SELECT * FROM public_members WHERE family_id=1 ORDER BY id;

DO $$
DECLARE
    author_id integer;
    row_id bigint;
    modified entries;
BEGIN
    SELECT id INTO STRICT author_id FROM public_members WHERE login='demo1';
    row_id := add_entry(author_id,'Повседневные','Продукты',current_date,125.50,'  Рынок  ');
    IF (SELECT note FROM entries WHERE id=row_id) IS DISTINCT FROM 'Рынок' THEN
        RAISE EXCEPTION 'Пробелы сохранились';
    END IF;
    modified := change_entry(author_id,row_id,'Повседневные','Продукты',current_date,140,'Покупка');
    RAISE NOTICE 'Операция % после изменения, сумма %', row_id, modified.amount;
    PERFORM change_entry(author_id,row_id,NULL,NULL,NULL,NULL,NULL,true);
    IF EXISTS (SELECT FROM journal WHERE id=row_id) OR
       (SELECT count(*) FROM history WHERE entry_id=row_id) <> 2 THEN
        RAISE EXCEPTION 'Ошибка журнала или истории';
    END IF;
    BEGIN
        UPDATE entries SET amount=1 WHERE id=row_id;
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Триггер пропустил изменение';
    EXCEPTION WHEN raise_exception THEN
        RAISE NOTICE 'Ожидаемый отказ триггера — %', SQLERRM;
    END;
    BEGIN
        PERFORM add_entry(author_id,'Крупные','Мебель',current_date,0,'Проверка');
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Функция пропустила ноль';
    EXCEPTION WHEN raise_exception THEN
        RAISE NOTICE 'Ожидаемый отказ функции — %', SQLERRM;
    END;
END $$;
SELECT entry_id, previous->>'amount' AS old_amount, current_data->>'amount' AS new_amount,
       current_data->>'deleted_at' AS deleted_at
FROM history ORDER BY id DESC LIMIT 2;
ROLLBACK;
