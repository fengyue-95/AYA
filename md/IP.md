**mysql**
mysql -uroot -p

CREATE USER 'root'@'192.168.1.23' IDENTIFIED BY '19950617';
GRANT ALL PRIVILEGES ON aya.* TO 'root'@'192.168.1.23';
FLUSH PRIVILEGES;


**neo4j**   
config 修改ip【宿主机ip】