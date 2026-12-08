SELECT b.title,c.name AS category FROM books b JOIN categories c ON c.id=b.category_id WHERE b.deleted=0;

SELECT r.reader_no,r.name,b.title,c.barcode,l.status,l.due_date FROM loans l JOIN readers r ON r.id=l.reader_id JOIN books b ON b.id=l.book_id JOIN copies c ON c.id=l.copy_id ORDER BY l.due_date;

SELECT b.title,COUNT(l.id) AS borrow_count FROM books b LEFT JOIN loans l ON l.book_id=b.id WHERE b.deleted=0 GROUP BY b.id,b.title ORDER BY borrow_count DESC;