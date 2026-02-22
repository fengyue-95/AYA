**mysql**
mysql -uroot -p

CREATE USER 'root'@'192.168.124.43' IDENTIFIED BY '19950617';
GRANT ALL PRIVILEGES ON aya.* TO 'root'@'192.168.124.43';
FLUSH PRIVILEGES;


**neo4j**   
config 修改ip【宿主机ip】