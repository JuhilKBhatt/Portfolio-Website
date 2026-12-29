// ./client/App.jsx

import React from "react";
import { Layout, Flex } from "antd";
import {
  BrowserRouter as Router,
  Routes,
  Route,
  Navigate,
  Link,
  useLocation
} from "react-router-dom";
import Navbar from "./components/Navbar";
import FooterComponent from "./components/Footer";
import { getNavList } from "./scripts/getNavList";
import LoadingScreen from "./components/LoadingScreen";
import RouteProgressBar from "./components/RouteProgressBar";
import "./styles/customApp.css";
import "./styles/customHeader.css";
import "./styles/customFooter.css";

const { Header, Content, Footer } = Layout;
const navItems = getNavList();

const AppLayout = () => {
  const location = useLocation();

  return (
    <>
      <RouteProgressBar />
      <div className="grid-background" />
      <Flex gap="middle" wrap>
        <Layout className="layoutStyle">
          {/* Header */}          
          <Header className="header-wrapper">
            <div className="headerStyle">
              <Navbar />
            </div>
          </Header>

          {/* Content */}
          <Content>
            <React.Suspense fallback={<LoadingScreen />}>
              <div key={location.pathname} className="page-transition-wrapper">
                <Routes location={location}>
                  {navItems.map(({ key, element }) => (
                    <Route key={key} path={key} element={React.createElement(element)} />
                  ))}
                  <Route path="/work" element={<Navigate to="/experience" replace />} />
                  <Route
                    path="*"
                    element={
                      <section className="not-found-container">
                        <p className="not-found-code">404 // ROUTE NOT FOUND</p>
                        <h1 className="not-found-title">Page Not Found</h1>
                        <p className="not-found-message">
                          The requested URL does not exist on this site.
                        </p>
                        <Link to="/" className="not-found-link">
                          Return to Overview
                        </Link>
                      </section>
                    }
                  />
                </Routes>
              </div>
            </React.Suspense>
          </Content>

          {/* Footer */}
          <Footer className="footerStyle">
            <FooterComponent />
          </Footer>
        </Layout>
      </Flex>
    </>
  );
};

const App = () => {
  return (
    <Router>
      <AppLayout />
    </Router>
  );
};

export default App;